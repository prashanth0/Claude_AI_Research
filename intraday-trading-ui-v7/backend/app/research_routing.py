"""Offline multi-provider extension of V7 AgentManager and its single task store."""
from __future__ import annotations

import asyncio
import os
import time
import uuid
from fastapi import HTTPException

from . import research_agent as agent, research_subscription as sub, provider_router as policy
from . import research_simulation as sim, research_records as records, research_tools as tools
from .provider_router import Stop
from .research_domains import checkpoint_view

ADAPTERS = {"codex": sub.CodexResearchModel, "copilot": sub.CopilotResearchModel}
RUNNING = {"PENDING", "PLANNING", "RUNNING"}


def require(ok, code="VALIDATION_FAILED"):
    if not ok:
        raise Stop(code)


def task_key(options):
    return str(uuid.uuid5(uuid.NAMESPACE_OID, "v7-fictional-routing-" + options.request_id))


def acquire(store):
    """Process-scoped exclusive lease. OS releases it even on abrupt exit."""
    agent.safe_directory(store.root, create=True)
    path = store.root / ".routing.lock"
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise Stop("UNSAFE_LOCK")
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError as exc:
        handle.close()
        raise HTTPException(409, "Another simulation owns the execution lease.") from exc


def view(task):
    public = task.model_copy(deep=True)
    public.checkpoint.results = []
    public.checkpoint.operations = []
    if public.status != "COMPLETED":
        public.checkpoint.analysis = None
        public.findings, public.interpretations, public.draft_hypotheses = [], [], []
        public.verified_citation_ids = []
    return public


def save(store, task):
    cp = task.checkpoint
    cp.last_active_at = time.time() if task.status in RUNNING else None
    cp.revision += 1
    cp.remaining = cp.budget(task)
    task.updated_at = agent.utc_now()
    if task.status not in RUNNING:
        if task.status != "PAUSED":
            task.completed_at = task.updated_at
        if cp.owner and cp.states.get(cp.owner) == "ACTIVE":
            cp.states[cp.owner] = "INACTIVE"
    store.save(task)


def scope(task):
    cp = task.checkpoint
    require(task_key(cp.options) == task.task_id and task.model_provider == "deterministic_fixture"
            and task.execution_mode == "DETERMINISTIC_LOCAL" and task.evidence_mode == "SYNTHETIC_DEMO")
    return agent.AgentRequest(objective=task.objective, instrument=task.instrument, routing=cp.options,
        requested_domains=task.requested_domains, evidence_mode=task.evidence_mode)


def inventory():
    q = tools.Listing(instrument=sub.fin.SYMBOL, domain=sub.fin.DOMAIN, synthetic=True)
    data = tools.inventory(q).model_dump(mode="json")
    require(data["status"] == "OK" and {s["evidence_id"] for s in data["sources"]} == sub.SOURCES
            and all(s["classification"] == "SYNTHETIC_ONLY" for s in data["sources"]), "EVIDENCE_ADMISSION")
    return data


def pins(data):
    return {s["evidence_id"]: s["artifact_sha256"] + "/" + s["source_sha256"] for s in data["sources"]}


def canonical(name, result, task):
    """Keep only approved fields, checking record locators and dependencies independently."""
    require(name in sub.ALLOWED and result.get("synthetic") is True and result.get("status") == "OK")
    tools.REGISTRY[name][1].model_validate(result)
    keep = {"synthetic": True, "status": "OK"}
    if name == "list_admitted_evidence":
        require(result == inventory(), "EVIDENCE_ADMISSION")
        keep["sources"] = result["sources"]
    elif name == "verify_research_citations":
        brief = next(r["result"] for r in task.checkpoint.results if r["name"] == "generate_research_brief")
        ids = agent._brief_citation_ids(brief)
        expected = [tools.Citation.model_validate(c).model_dump(mode="json")
                    for c in records.verify_citations(task.mcp_task_id, ids, True)]
        require(len(ids) == 63 and result["checks"] == expected and
                all(c["status"] == "VERIFIED" for c in expected), "CITATION_INTEGRITY")
        keep["message"] = "Record linkage only."
        keep["checks"] = expected
    elif name in ("get_financial_statements", "calculate_financial_metrics", "generate_research_brief"):
        projected = tools.project(sub.fin.analyze(sub.fin.financial_registry().evaluate(), synthetic=True),
            include_values=name != "calculate_financial_metrics", include_calculations=name != "get_financial_statements")
        require(all(result[k] == v for k, v in projected.items()), "ALTERED_CELLS")
        keep.update(projected)
        if name == "generate_research_brief":
            require(result["instrument"] == task.instrument and not result["technical_examples"])
            brief = records.checked_task(result["task_id"], True).brief
            require(tools.project(records.may_return(brief, True)) == projected, "BRIEF_MISMATCH")
            keep["task_id"] = result["task_id"]
    else:
        raise Stop("UNEXPECTED_ACTION")
    return keep


def facts(task):
    context, brief = sub.snapshot(task.checkpoint.results)
    ids = agent._brief_citation_ids(brief)
    require(len(ids) == len(context["verified"]) == 63 and set(ids) == set(context["verified"]))
    rejected = []
    findings = agent._facts_from_brief({**brief, "sources": inventory()["sources"]},
                                       set(ids), task.evidence_mode, rejected)
    require(not rejected and len(findings) == 63, "UNSUPPORTED_FACTS")
    return ids, findings


def revalidate(task):
    cp = task.checkpoint
    request = scope(task)
    require(cp.fingerprints == pins(inventory()), "EVIDENCE_CHANGED")
    require(len(task.tool_calls) == len(cp.results) == task.attempted_tools and
            sum(cp.requests.values()) == task.model_calls and
            len(cp.operations) == task.attempted_tools + task.model_calls and
            len({op.id for op in cp.operations}) == len(cp.operations) and
            all(op.status == "COMPLETED" for op in cp.operations), "UNRECONCILED")
    require(cp.changes <= policy.MAX_CHANGES and cp.sessions <= policy.MAX_SESSIONS
            and task.model_calls <= policy.MAX_REQUESTS and task.attempted_tools <= policy.MAX_TOOLS)
    if task.plan:
        require([t.objective for t in task.plan.tasks] == list(sim.STEPS.values()))
    for entry, call in zip(cp.results, task.tool_calls):
        name, row = entry["name"], entry["result"]
        require(name == call.name and agent._tool_call_matches_request(request, name, call.arguments))
        tools.REGISTRY[name][0].model_validate(call.arguments)
        if "sources" in row:
            require(row["sources"] == inventory()["sources"])
        if "task_id" in row:
            require(row["task_id"] == task.mcp_task_id)
            brief = records.checked_task(row["task_id"], True).brief
            require(all(row[k] == v for k, v in tools.project(records.may_return(brief, True)).items()))
        if "checks" in row:
            require(row == canonical(name, row, task), "CITATION_INTEGRITY")
    sub.snapshot(cp.results)
    if task.verified_citation_ids or task.status == "COMPLETED":
        ids, findings = facts(task)
        require(task.verified_citation_ids == ids and task.findings == findings)
    if task.status == "COMPLETED":
        require((task.interpretations, task.draft_hypotheses) == notes(cp.owner))
    expected = checkpoint_view(task) if task.status == "COMPLETED" and cp.domain_version else None
    if cp.options.cross and cp.results:
        from .cross_lab import lookup
        if expected is None:
            expected = {'cross_lab': lookup(cp.options.cross)}
        digest = agent._digest(expected['cross_lab'])
        require(all(t.get('cross_digest') == (digest if t['tools'] else None)
                    for t in cp.transitions), 'EVIDENCE_CHANGED')
    require(cp.analysis == expected, "EVIDENCE_CHANGED")
    cp.verified_at = agent.utc_now()


def notes(provider):
    return ([agent.ClaimDraft(kind="MODEL_INTERPRETATION", text=sim.INTERPRETATION,
                              citation_ids=sim.SUPPORT, origin_provider=provider)],
            [agent.DraftHypothesis(statement=sim.HYPOTHESIS, supporting_citation_ids=sim.SUPPORT,
                                   limitations=[sim.LIMIT], origin_provider=provider)])


def stop_pending(task, status):
    for op in task.checkpoint.operations:
        if op.status == "PENDING":
            op.status = status


def cancel_idle(manager, task_id):
    with acquire(manager.store):
        task = manager.store.get(task_id)
        if task.status not in RUNNING | {"PAUSED"}:
            raise HTTPException(409, "Task already ended.")
        task.status = "CANCELLED"
        task.checkpoint.cancelled = True
        stop_pending(task, "CANCELLED")
        save(manager.store, task)
        return view(task)


def reopen(manager, task):
    if task.status in RUNNING and task.task_id not in manager._active:
        try:
            lease = acquire(manager.store)
        except HTTPException:
            return view(task)
        with lease:
            task = manager.store.get(task.task_id)
            if task.status in RUNNING:
                cp = task.checkpoint
                # A lost worker cannot attest how long it ran past its last commit.
                gap = time.time() - (cp.last_active_at or 0)
                cp.active_seconds += gap if gap >= 0 else policy.MAX_SECONDS
                if any(op.status == "PENDING" for op in cp.operations):
                    stop_pending(task, "AMBIGUOUS")
                    task.status, task.error_code = "FAILED", "INTERRUPTED_IN_FLIGHT"
                else:
                    task.status, task.checkpoint.pause_reason = "PAUSED", "INTERRUPTED"
                    if cp.active_seconds >= policy.MAX_SECONDS:
                        task.status, task.error_code = "LIMIT_REACHED", "DURATION_LIMIT"
                save(manager.store, task)
    if task.status in ("COMPLETED", "PAUSED"):
        try:
            revalidate(task)
        except Exception:
            task.status, task.error_code = "STALE", "EVIDENCE_RECHECK_FAILED"
            task.user_message = "Saved findings withheld. The checkpoint or cited evidence changed."
    return view(task)


class RoutedRun:
    def __init__(self, store, task, test_id):
        self.store, self.task, self.cp = store, task, task.checkpoint
        self.test_id = test_id
        self.request = scope(task)
        self.tick = time.monotonic()

    def charge(self):
        now = time.monotonic()
        self.cp.active_seconds += now - self.tick
        self.tick = now

    def commit(self):
        self.charge()
        save(self.store, self.task)

    def guard(self):
        self.charge()
        cp, task = self.cp, self.task
        require(not cp.cancelled and task.status in RUNNING, "CANCELLED")
        require(time.time() < cp.authorized_until, "AUTHORIZATION_EXPIRED")
        require(cp.active_seconds < policy.MAX_SECONDS, "DURATION_LIMIT")
        require(task.model_calls < policy.MAX_REQUESTS, "REQUEST_LIMIT")
        require(task.attempted_tools < policy.MAX_TOOLS, "TOOL_LIMIT")

    def choose(self):
        self.guard()
        cp = self.cp
        now = cp.simulated_time
        return policy.select(cp, sim.signals(cp, now), now, available=True, authorized=True)

    async def route(self, new_session):
        cp, task = self.cp, self.task
        provider, reason = self.choose()
        old = cp.owner
        if old and cp.states[old] != "READY":
            cp.failed_at[old] = cp.simulated_time
        if not provider:
            task.status, cp.pause_reason = "PAUSED", reason
            task.user_message = "Simulation paused. No automatic spending or fallback."
            return False
        if new_session or provider != old:
            require(cp.sessions < policy.MAX_SESSIONS, "SESSION_LIMIT")
            self.commit()
            await asyncio.sleep(0)
            disk = self.store.get(task.task_id)
            require(disk == task, "CHECKPOINT_CONFLICT")
            revalidate(disk)
            cp.verified_at = disk.checkpoint.verified_at
            require(self.choose()[0] == provider, "ELIGIBILITY_CHANGED")
            if old and old != provider:
                cp.changes += 1
            cp.sessions += 1
            cp.owner = provider
            cp.transitions.append(dict(at=agent.utc_now(), previous=old, provider=provider,
                reason=("RECOVERY_" + reason if new_session and old else reason),
                tools=task.attempted_tools, requests=task.model_calls))
            if cp.options.cross and cp.results:
                cp.transitions[-1]['cross_digest'] = agent._digest(cp.analysis['cross_lab'])
            self.adapter = ADAPTERS[provider]("offline-fixture", sim.FixtureTurns())
            self.commit()
        cp.states[provider] = "ACTIVE"
        return True

    def reserve(self, kind, key):
        self.guard()
        task, cp = self.task, self.cp
        require(self.choose()[0] == cp.owner, "ELIGIBILITY_CHANGED")
        cp.states[cp.owner] = "ACTIVE"
        require(not any(op.status == "PENDING" or op.id == key for op in cp.operations), "DUPLICATE")
        require(cp.fingerprints == pins(inventory()), "EVIDENCE_CHANGED")
        if kind == "tool":
            task.attempted_tools += 1
        else:
            task.model_calls += 1
            cp.requests[cp.owner] += 1
        op = policy.Operation(id=key, at=agent.utc_now(), kind=kind, provider=cp.owner)
        cp.operations.append(op)
        self.commit()
        self.charge()
        require(self.cp.active_seconds < policy.MAX_SECONDS, "DURATION_LIMIT")
        require(time.time() < self.cp.authorized_until, "AUTHORIZATION_EXPIRED")
        return op

    async def generate(self, stage, schema):
        task, cp = self.task, self.cp
        op = self.reserve(stage, agent._digest([task.task_id, stage, task.model_calls]))
        value, usage = await self.adapter.generate(stage, {
            "request": self.request.model_dump(mode="json"), "tools": self.client.tools,
            "results": cp.results, "continuation": {"completed": cp.completed, "pending": cp.pending}},
            schema, max_output_tokens=1024)
        require(usage == agent.ModelUsage(), "UNEXPECTED_USAGE")
        op.status = "COMPLETED"
        return value

    async def invoke(self, decision):
        task, cp = self.task, self.cp
        name, args = decision.tool_name, decision.arguments
        require(name in sim.STEPS and agent._tool_call_matches_request(self.request, name, args))
        require(decision.explanation == sim.STEPS[name], "UNTRUSTED_ACTION")
        tools.REGISTRY[name][0].model_validate(args)
        key = agent._digest([task.task_id, name, args])
        op = self.reserve("tool", key)
        raw = await self.client.call(name, args)
        row = canonical(name, raw, task)
        if cp.options.cross and not cp.results:
            from .cross_lab import lookup
            self.guard()
            cp.analysis = {'cross_lab': lookup(cp.options.cross)}
        cp.results.append({"name": name, "result": row})
        sub.snapshot(cp.results)
        task.tool_calls.append(agent.AgentToolCall(name=name, explanation=decision.explanation,
            arguments=args, argument_fingerprint=agent._digest(args), status="OK", summary=agent._summary(row),
            started_at=op.at, completed_at=agent.utc_now()))
        if "task_id" in row:
            task.mcp_task_id = row["task_id"]
        if "checks" in row:
            task.verified_citation_ids, task.findings = facts(task)
        cp.completed.append("q" + str(list(sim.STEPS).index(name)+1))
        cp.pending = [step.id for step in task.plan.tasks if step.id not in cp.completed]
        op.status = "COMPLETED"
        cp.simulated_time += policy.COOLDOWN
        cp.verified_at = agent.utc_now()
        self.commit()

    async def investigate(self):
        cp, task = self.cp, self.task
        self.guard()
        async with agent.StdioMCPClient(allow_demo=True, allow_save=True, allow_history=True,
                                       test_run_id=self.test_id) as client:
            self.client = client
            sub.describe(client.tools)
            task.discovered_tools = sorted(tool["name"] for tool in client.tools)
            task.mcp_protocol_version = client.protocol_version
            if not await self.route(True):
                return
            if not task.plan:
                plan = await self.generate("plan", agent.ResearchPlan)
                require([s.objective for s in plan.tasks] == list(sim.STEPS.values())
                        and plan.completion_criteria == sim.CRITERIA)
                task.plan, task.plan_revisions = plan, [plan]
                cp.pending = [s.id for s in plan.tasks]
            task.status = "RUNNING"
            self.commit()
            while await self.route(False):
                decision = await self.generate("decision", agent.AgentDecision)
                if decision.action == "FINISH":
                    require(not cp.pending and task.verified_citation_ids)
                    break
                require(decision.action == "CALL_TOOL")
                await self.invoke(decision)
            else:
                return
            require(await self.route(False))
            draft = await self.generate("synthesis", agent.SynthesisDraft)
            interpretations, hypotheses = notes(cp.owner)
            require(draft == agent.SynthesisDraft(
                claims=[interpretations[0].model_copy(update={"origin_provider": None})],
                hypotheses=[agent.HypothesisDraft(text=sim.HYPOTHESIS, citation_ids=sim.SUPPORT)],
                missing_information=[sim.GAP], limitations=[sim.LIMIT])
                and set(sim.SUPPORT) <= set(task.verified_citation_ids), "UNSUPPORTED_INTERPRETATION")
            task.interpretations, task.draft_hypotheses = interpretations, hypotheses
            task.missing_information, task.limitations = draft.missing_information, draft.limitations
            task.domain_status = {sub.fin.DOMAIN: "SYNTHETIC_ONLY"}
            task.status = "COMPLETED"
            if cp.domain_version:
                complete = checkpoint_view(task)
                if cp.options.cross:
                    require(cp.analysis == {'cross_lab': complete['cross_lab']}, 'EVIDENCE_CHANGED')
                cp.analysis = complete
            revalidate(task)
            task.user_message = "Deterministic simulation completed using verified fictional records."

    async def run(self):
        cp, task = self.cp, self.task
        try:
            async with asyncio.timeout(max(0, policy.MAX_SECONDS - cp.active_seconds)):
                await self.investigate()
        except asyncio.CancelledError:
            cp.cancelled, task.status = True, "CANCELLED"
            stop_pending(task, "CANCELLED")
        except TimeoutError:
            task.status, task.error_code = "FAILED", "AMBIGUOUS_TIMEOUT"
            stop_pending(task, "AMBIGUOUS")
        except Stop as exc:
            task.error_code = str(exc)
            task.status = "LIMIT_REACHED" if task.error_code.endswith("_LIMIT") else "FAILED"
            if task.error_code == "AUTHORIZATION_EXPIRED" and not any(
                    op.status == "PENDING" for op in cp.operations):
                task.status, cp.pause_reason = "PAUSED", task.error_code
            stop_pending(task, "FAILED")
        except Exception as exc:
            task.status, task.error_code = "FAILED", type(exc).__name__.upper()
            stop_pending(task, "FAILED" if isinstance(exc, ValueError) else "AMBIGUOUS")
        finally:
            if task.status in ("FAILED", "LIMIT_REACHED"):
                task.user_message = "Simulation stopped. No retry or alternative execution."
            self.commit()


def schedule(manager, task, lease, test_id):
    runner = RoutedRun(manager.store, task, test_id)
    task.status = "PENDING"
    task.user_message, task.error_code, task.checkpoint.pause_reason = None, None, None
    runner.commit()
    job = asyncio.create_task(runner.run())
    manager._active[task.task_id] = job

    def release(done):
        lease.close()
        if manager._active.get(task.task_id) is done:
            manager._active.pop(task.task_id)
        manager._done(task.task_id, done)

    job.add_done_callback(release)
    return view(task)


def launch(manager, initial, request, test_id):
    lease = acquire(manager.store)
    try:
        initial.task_id = task_key(request.routing)
        if (manager.store.root / f"{initial.task_id}.json").exists():
            raise HTTPException(409, "Duplicate simulation. Reopen the existing record.")
        initial.model_name = "offline-routing-simulation"
        initial.checkpoint = policy.Checkpoint(options=request.routing, domain_version="0.5A.1",
            authorized_until=time.time()+policy.AUTH_SECONDS, fingerprints=pins(inventory()))
        return schedule(manager, initial, lease, test_id)
    except BaseException:
        lease.close()
        raise


def recover(manager, task_id, event):
    """An explicit offline signal stands in for future authorized quota notifications."""
    if any(not job.done() for job in manager._active.values()):
        raise HTTPException(409, "A research task is running.")
    lease = acquire(manager.store)
    try:
        task = manager.store.get(task_id)
        cp = task.checkpoint
        require(cp and task.status == "PAUSED" and not cp.cancelled and event.revision == cp.revision)
        try:
            revalidate(task)
        except Exception as exc:
            raise Stop("EVIDENCE_RECHECK_FAILED") from exc
        require(cp.sessions < policy.MAX_SESSIONS and cp.recovery_count < policy.MAX_SESSIONS)
        if event.renew:
            cp.authorized_until = time.time() + policy.AUTH_SECONDS
        require(cp.authorized_until > time.time() and (cp.options.auto_resume or event.renew))
        cp.recovered = event.provider
        cp.recovery_count += 1
        cp.simulated_time += policy.COOLDOWN
        now = cp.simulated_time
        provider, _ = policy.select(cp, sim.signals(cp, now), now, authorized=True,
            available=min(cp.budget(task)[k] for k in ("seconds", "tools", "requests")) > 0)
        require(provider is not None)
        return schedule(manager, task, lease, manager.test_run_id)
    except BaseException:
        lease.close()
        raise

"""SDK session event adapter. No login, session factory, network access or tool execution."""
import asyncio
import json


class TransportStop(RuntimeError):
    """All transport failures require reconciliation before any routing change."""


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise TransportStop('DUPLICATE_FIELD')
    return result


class SessionBridge:
    """Consumes one already-authorized SDK-shaped session. No credentials or automatic retries."""
    def __init__(self, session):
        self.session = session
        self.used = False

    async def exchange(self, request, timeout):
        if self.used or not 0 < timeout <= 300:
            raise TransportStop('RESERVATION')
        self.used = True
        prompt = json.dumps(request, allow_nan=False, separators=(',', ':'))
        if len(prompt.encode()) > 65536:
            raise TransportStop('REQUEST_SIZE')
        loop = asyncio.get_running_loop()
        done = loop.create_future()
        chunks, final = [], []
        message_id = None

        def receive(event):
            nonlocal message_id
            if done.done():
                return
            kind = event.type.value
            data = event.data
            try:
                if kind in ('assistant.message_delta', 'assistant.message'):
                    if final or (message_id and message_id != data.message_id):
                        raise TransportStop('AMBIGUOUS_RESPONSE')
                    message_id = data.message_id
                    if kind.endswith('_delta'):
                        chunks.append(data.delta_content)
                    else:
                        if getattr(data, 'tool_requests', None):
                            raise TransportStop('NATIVE_TOOL')
                        final.append(data.content)
                    if len(chunks) > 2048 or sum(map(len, chunks + final)) > 65536:
                        raise TransportStop('OUTPUT_SIZE')
                elif kind == 'session.idle':
                    if data.aborted or not final or (chunks and ''.join(chunks) != final[0]):
                        raise TransportStop('UNCONFIRMED_RESPONSE')
                    value = json.loads(final[0], object_pairs_hook=unique,
                                       parse_constant=invalid)
                    if not isinstance(value, dict):
                        raise TransportStop('INVALID_JSON')
                    done.set_result(value)
                elif kind in ('session.error', 'model.call_failure'):
                    raise TransportStop('PROVIDER_ERROR')
                elif kind.startswith(('tool.', 'permission.')):
                    raise TransportStop('NATIVE_TOOL')
                elif kind not in ('assistant.turn_start','assistant.turn_end','user.message'):
                    raise TransportStop('UNREVIEWED_EVENT')
            except TransportStop as exc:
                done.set_exception(exc)
            except (ValueError, AttributeError, TypeError, RecursionError):
                done.set_exception(TransportStop('INVALID_JSON'))

        off = self.session.on(lambda event: loop.call_soon_threadsafe(receive, event))
        try:
            async with asyncio.timeout(timeout):
                await self.session.send(prompt)
                return await done
        except BaseException as exc:
            try:
                await asyncio.wait_for(self.session.abort(), 2)
            except Exception as failure:
                raise TransportStop('ABORT_UNCONFIRMED') from failure
            if isinstance(exc, (asyncio.CancelledError, TransportStop)):
                raise
            raise TransportStop('TIMEOUT' if isinstance(exc, TimeoutError) else 'SEND_ERROR') from exc
        finally:
            off()


def invalid(_):
    raise TransportStop('INVALID_JSON')


class CopilotReplay:
    """Offline adapter test only. Accepts no genuine session or model selection."""
    def __init__(self, exchange):
        self.exchange = exchange

    async def complete_json(self, *, provider, model, stage, payload, schema,
                            max_output_tokens, system_instruction):
        from .research_agent import ModelUsage
        from .research_providers import DEMO, OBJECTIVE
        if (provider != 'copilot' or model != 'offline-fixture' or stage not in ('plan','decision','synthesis')
                or payload.get('company') != DEMO or payload.get('objective') != OBJECTIVE
                or not 0 < max_output_tokens <= 8192):
            raise TransportStop('SCOPE')
        request = dict(stage=stage, payload=payload, schema=schema, instructions=system_instruction,
                       max_output_tokens=max_output_tokens)
        return await self.exchange(request), ModelUsage()


class WorkerReplay(CopilotReplay):
    """Opt-in local integration harness. One worker for a single synthetic investigation."""
    def __init__(self):
        super().__init__(self.roundtrip)
        self.process = None

    async def __aenter__(self):
        from pathlib import Path
        from .research_isolation import disposable
        base = Path(__file__).resolve().parents[1]
        python = base.parents[1] / 'copilot-worker-04c4a/Scripts/python.exe'
        self.profile = disposable()
        cwd, env = self.profile.__enter__()
        env['COPILOT_SKIP_CLI_DOWNLOAD'] = '1'
        try:
            self.process = await asyncio.create_subprocess_exec(
                str(python), '-I', '-B', str(base / 'copilot_replay_worker.py'),
                cwd=cwd, env=env, stdin=-1, stdout=-1, stderr=-3)
            return self
        except BaseException:
            self.profile.__exit__(None, None, None)
            raise

    async def __aexit__(self, *exc):
        try:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 4)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
        finally:
            self.profile.__exit__(*exc)

    async def roundtrip(self, request):
        from .research_simulation import FixtureTurns
        answer, _ = await FixtureTurns().complete_json(provider='copilot', **request)
        data = json.dumps(dict(request=request, fixture=answer), allow_nan=False).encode()
        if len(data) >= 131072:
            raise TransportStop('REQUEST_SIZE')
        async with asyncio.timeout(15):
            self.process.stdin.write(data + b'\n')
            await self.process.stdin.drain()
            reply = await self.process.stdout.readline()
        if not reply or json.loads(reply, object_pairs_hook=unique) != answer:
            raise TransportStop('REPLAY_MISMATCH')
        return answer

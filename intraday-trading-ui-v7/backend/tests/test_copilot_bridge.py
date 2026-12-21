import asyncio
from types import SimpleNamespace
from pathlib import Path
import pytest
from app.copilot_transport import SessionBridge, WorkerReplay, TransportStop
from test_research_routing import a, r, verify, request, finish, isolated_mcp_test_run, MILESTONE_04A


class Session:
    aborted = False
    closed = False

    def __init__(self, kind):
        self.kind = kind

    def on(self, receiver):
        self.receive = receiver
        return lambda: setattr(self, 'closed', True)

    async def send(self, prompt):
        if self.kind == 'wait':
            await asyncio.sleep(10)
        data = SimpleNamespace(content='{"x":1,"x":2}', message_id='1', aborted=False)
        for name in (self.kind, 'session.idle'):
            self.receive(SimpleNamespace(type=SimpleNamespace(value=name), data=data))

    async def abort(self):
        self.aborted = True


@pytest.mark.parametrize('kind,reason', [
    ('session.error','PROVIDER_ERROR'), ('permission.request','NATIVE_TOOL'),
    ('assistant.message','DUPLICATE_FIELD'), ('unknown','UNREVIEWED_EVENT'),
    ('session.idle','UNCONFIRMED_RESPONSE'), ('wait','TIMEOUT')])
def test_stops(kind, reason):
    session = Session(kind)
    with pytest.raises(TransportStop, match=reason):
        asyncio.run(SessionBridge(session).exchange({}, .1))
    assert session.aborted and session.closed


def test_cancel():
    async def run():
        session = Session('wait')
        task = asyncio.create_task(SessionBridge(session).exchange({}, 3))
        await asyncio.sleep(.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert session.aborted and session.closed
    asyncio.run(run())


@pytest.mark.parametrize('start', ['copilot','codex'])
def test_sdk_round_trip(tmp_path, monkeypatch, isolated_mcp_test_run, start):
    if not (Path(__file__).resolve().parents[3]/'copilot-worker-04c4a/Scripts/python.exe').exists():
        pytest.skip('Dedicated SDK worker unavailable')
    work = MILESTONE_04A / ('test_' + isolated_mcp_test_run)
    monkeypatch.setattr(a.offline_research, 'TASK_STORE_PATH', work/'tasks')
    monkeypatch.setattr(a.evidence_admission, 'DEMO_ROOT', work/'fixtures')
    manager = a.AgentManager(a.AgentTaskStore(tmp_path/'agent'), test_run_id=isolated_mcp_test_run)

    async def run():
        async with WorkerReplay() as worker:
            monkeypatch.setitem(r.ADAPTERS, 'copilot', lambda model, _: r.sub.CopilotResearchModel(model, worker))
            task = await finish(manager, manager.start(request(start,'round_trip')))
            verify(task, [start,'codex' if start=='copilot' else 'copilot',start])
            assert task.checkpoint.remaining['tools'] == 15
            assert len(task.discovered_tools) == 7
            restored = await a.AgentManager(manager.store).reopen(task.task_id)
            assert restored.checkpoint.analysis == task.checkpoint.analysis
            assert restored.checkpoint.analysis['coverage'] == '5/10 ready'
    asyncio.run(run())

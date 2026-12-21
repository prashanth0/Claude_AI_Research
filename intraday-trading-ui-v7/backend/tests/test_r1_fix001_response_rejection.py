"""Offline regression for R1-B08; no provider or MCP subprocesses."""
import asyncio
import json
import pytest
from pydantic import ValidationError
from app import research_agent as a, research_subscription as sub, research_tools as tools
from test_research_agent import ScriptedClient, _request
from test_research_subscription import request, selection

class Transport:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = 0
    async def complete_json(self, **kw):
        self.calls += 1
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return value, a.ModelUsage()

@pytest.mark.parametrize('provider', [sub.CodexResearchModel, sub.CopilotResearchModel])
@pytest.mark.parametrize('bad', [None, [], {'action':'TRADE'}, selection('shell'), selection(command='run'), selection('verify_research_citations'), selection('get_evidence_details', source='OTHER'), json.JSONDecodeError('bad JSON','!',0)])
def test_subscription_rejects_then_accepts_fresh_response(provider,bad):
    transport = Transport([bad, selection('list_admitted_evidence')])
    model = provider('offline-test', transport)
    payload = {'results':[], 'tools':tools.contracts()}
    async def check():
        with pytest.raises((ValueError, ValidationError)):
            await model.generate('decision',payload,a.AgentDecision,max_output_tokens=3000)
        assert transport.calls == 1
        good,_ = await model.generate('decision',payload,a.AgentDecision,max_output_tokens=3000)
        assert good.tool_name == 'list_admitted_evidence'
        assert good.arguments['synthetic'] is True
        assert transport.calls == 2
    asyncio.run(check())

@pytest.mark.parametrize('stage,bad', [('plan',{}),('decision',{'action':'CALL_TOOL','explanation':'missing tool'}),('decision',{'action':'FINISH','tool_name':'shell','explanation':'invalid'}),('decision',{'action':'TRADE','explanation':'invalid'}),('decision',{'action':'FINISH','explanation':'valid','extra':'invalid'})])
def test_manager_fails_closed(stage,bad,tmp_path):
    class Model(a.DeterministicFixtureModel):
        async def generate(self,current,payload,response_model,**kw):
            if current == stage:
                return bad,a.ModelUsage()
            return await super().generate(current,payload,response_model,**kw)
    client=ScriptedClient(lambda *_: pytest.fail('Rejected response reached tool execution'))
    store=a.AgentTaskStore(tmp_path/'tasks')
    manager=a.AgentManager(store,agent_factory=lambda store,**kw:a.ResearchAgent(store,model=Model(),client_factory=lambda **_:client,**kw))
    async def check():
        task=manager.start(_request())
        await manager._active[task.task_id]
        saved=store.get(task.task_id)
        assert saved.status=='FAILED' and saved.error_code=='VALIDATIONERROR'
        assert not saved.findings and not saved.interpretations and not saved.draft_hypotheses
        assert not client.calls
        assert not [t for t in store.list() if t.status=='COMPLETED']
    asyncio.run(check())

@pytest.mark.parametrize('provider',[sub.CodexResearchModel,sub.CopilotResearchModel])
def test_subscription_actual_scope_rejected_before_transport(provider):
    transport=Transport([])
    model=provider('offline-test',transport)
    with pytest.raises(ValueError):
        asyncio.run(model.generate('plan',{'request':request(evidence_mode='ACTUAL_ONLY').model_dump(),'tools':tools.contracts()},a.ResearchPlan,max_output_tokens=3000))
    assert transport.calls==0

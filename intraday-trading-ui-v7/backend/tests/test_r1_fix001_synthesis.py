"""Synthetic tool boundary tests; no real MCP or provider calls."""
import asyncio
import uuid
import pytest
from app import research_agent as a
from test_research_agent import ScriptedClient, _request, _stored_task

CID='DEMO-FY-2025/revenue'
BAD='UNVERIFIED/revenue'

@pytest.mark.parametrize('mode',['mixed','invalid_schema','no_verified','mismatched_verification'])
def test_synthesis_gate(mode,tmp_path):
    calls=[]
    class Model(a.DeterministicFixtureModel):
        async def generate(self,stage,payload,response_model,**kw):
            if stage!='synthesis':
                return await super().generate(stage,payload,response_model,**kw)
            calls.append(stage)
            if mode=='invalid_schema':
                return {'hypotheses':[{'text':42}]},a.ModelUsage()
            return {'claims':[
                {'kind':'VERIFIED_OBSERVATION','text':'Invented fact','citation_ids':[CID]},
                {'kind':'MODEL_INTERPRETATION','text':'Unsupported interpretation','citation_ids':[BAD]},
                {'kind':'MODEL_INTERPRETATION','text':'Linked interpretation','citation_ids':[CID]},
            ],'hypotheses':[
                {'text':'Unlinked hypothesis','citation_ids':[]},
                {'text':'Mixed unsupported hypothesis','citation_ids':[CID,BAD]},
                {'text':'Linked draft','citation_ids':[CID]},
            ]},a.ModelUsage()
    brief_id=str(uuid.uuid4())
    row={'citation_id':CID,'evidence_id':'DEMO-FY-2025','metric':'revenue','period':'FY 2025','normalized':'1500','normalized_unit':'fictional units'}
    def response(name,args):
        result={'status':'OK','synthetic':True}
        if name=='list_admitted_evidence': result['sources']=[{'evidence_id':'DEMO-FY-2025'}]
        elif name=='get_financial_statements': result['observations']=[row]
        elif name=='generate_research_brief': result.update(task_id=brief_id,observations=[row],calculations=[])
        elif name=='verify_research_citations': result['checks']=[{'id':BAD if mode=='mismatched_verification' else CID,'status':'INVALID' if mode=='no_verified' else 'VERIFIED'}]
        else: pytest.fail(name)
        return result
    client=ScriptedClient(response)
    store=a.AgentTaskStore(tmp_path/'tasks')
    req=_request(evidence_mode='SYNTHETIC_DEMO',objective='Review fictional Reliance revenue FY 2025')
    manager=a.AgentManager(store,agent_factory=lambda store,**kw:a.ResearchAgent(store,model=Model(),client_factory=lambda **_:client,**kw))
    async def check():
        task=manager.start(req)
        await manager._active[task.task_id]
        saved=store.get(task.task_id)
        if mode=='mixed':
            assert saved.status=='COMPLETED',saved.error_code
            assert len(saved.findings)==1 and '1500' in saved.findings[0].statement
            assert [x.text for x in saved.interpretations]==['Linked interpretation']
            assert [x.statement for x in saved.draft_hypotheses]==['Linked draft']
            assert len(saved.unsupported_claims)==4
        else:
            assert saved.status=={'invalid_schema':'FAILED','no_verified':'INSUFFICIENT_EVIDENCE','mismatched_verification':'REJECTED'}[mode],saved.error_code
            assert not saved.findings and not saved.interpretations and not saved.draft_hypotheses
            follow=req.model_copy(update={'use_history':True})
            current=_stored_task(store,follow)
            agent=a.ResearchAgent(store)
            agent.started=asyncio.get_running_loop().time()
            _,reusable=await agent._revalidate_memory(follow,ScriptedClient(lambda *_:pytest.fail('Rejected task reused')),current)
            assert not reusable
        assert calls==([] if mode=='mismatched_verification' else ['synthesis'])
    asyncio.run(check())

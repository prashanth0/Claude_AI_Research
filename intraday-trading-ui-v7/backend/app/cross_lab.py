"""Closed read projections shared by V7, the seven-tool MCP server and recovery."""
from math import ceil
from . import cross_sources as src, cross_graph as graph
from .cross_investigation import OBJECTIVES, RULES, Steps, investigate
from .cross_hypotheses import coordinate
from . import validation_lab

PAGE=40


def catalog():
    return dict(classification=graph.STATUS,domains=list(RULES),objectives={k:v[0] for k,v in OBJECTIVES.items()},
        cuts={k:t.isoformat() for k,t in src.CUTS.items()},sessions=[5,3],
        cases=[dict(scene=k,issuer=src.external.ex.CASES[v[0]],selection=f'CROSS_{k}_5_full_Discover')
               for k,v in src.CASES.items()])


def lookup(identifier,steps=None):
    prefix,case,width,cut,objective=identifier.split('_')
    if prefix!='CROSS' or width not in ('3','5'):
        raise ValueError('Unknown selection')
    d,r,work=investigate(case,int(width),cut,objective,steps=steps)
    coordinate(d,r,work)
    data=d.g.seal()
    work.record('Verify citations')
    if not graph.verify(data):
        raise ValueError('Invalid graph')
    refs=data['sources']
    for group in ('findings','explanations','hypotheses','contradictions'):
        for row in r[group]:
            if (not row['citations'] and row.get('kind')!='Withheld evidence'
                    or not set(row['citations'])<=refs.keys()):
                raise ValueError('Invalid evidence reference')
    work.record('Prepare checkpoint')
    result=dict(r,selection=identifier,issuer=d.issuer,classification=graph.STATUS,graph=data,
        fingerprint=data['fingerprint'],cutoff=d.at.isoformat(),sessions=d.n,
        evidence=d.values,issues=d.issues,readiness=d.readiness,
        history=dict(trace=work.trace,remaining=['Resolve evidence gaps','Seek separate validation authorization'],
                     revision=r['plan']['revision'],verified=sorted(refs),stepsRemaining=work.limit-len(work.trace)))
    result['validation_framework']=validation_lab.verification()
    result['validation_status']='EVIDENCE_UNAVAILABLE'
    result['genuine_evaluation']='DISABLED'
    result['experiment_history']=[]
    return result


def saved_history(identifier,task_id):
    from . import research_agent as agent, research_routing as routing, research_tool_audit as audit
    store=agent.AgentTaskStore() if audit.STORE.name=='research_tool_audit' else agent.AgentTaskStore(audit.STORE.parent/'agent')
    try:
        task=store.get(task_id)
        cp=task.checkpoint
        if task.status!='COMPLETED' or not cp or cp.options.cross!=identifier:
            raise ValueError('Wrong task')
        routing.revalidate(task)
        return dict(transitions=cp.transitions,revision=cp.revision,remaining=cp.remaining,
                    graph=cp.analysis['cross_lab']['fingerprint'])
    except (OSError,agent.AgentStoreError,routing.Stop,KeyError) as exc:
        raise ValueError('Unavailable checkpoint') from exc


def view(q):
    if q.evidence_id=='CROSS_CATALOG':
        return catalog()
    r=lookup(q.evidence_id,Steps(q.cross_step_limit or 24))
    result={k:r[k] for k in ('selection','classification','fingerprint','issuer','cutoff','sessions','objective','status','readiness')}
    part=q.cross_view
    if part=='verify':
        sources=r['graph']['sources']
        result['checks']=[]
        for ref in q.citation_ids:
            ok=ref in sources and q.report_sha256==r['fingerprint']
            result['checks'].append(dict(id=ref,status='VERIFIED' if ok else 'INVALID',
                                         fingerprint=sources[ref]['fingerprint'] if ok else None))
    elif part=='graph':
        data=r['graph']
        page=q.cross_page or 0
        pages=ceil(max(len(data[k]) for k in ('nodes','edges'))/PAGE)
        if page>=pages:
            raise ValueError('Page out of range')
        result.update(page=page,pages=pages,graph={k:v[PAGE*page:PAGE*(page+1)]
            if k in ('nodes','edges') else v for k,v in data.items()})
    elif part=='validation':
        result[part]=[dict(id=h['id'],spec=h['validation'],
            lifecycle='VALIDATION_SPECIFICATION_READY',readiness='EVIDENCE_UNAVAILABLE')
            for h in r['hypotheses']]
        result['synthetic_verification']=validation_lab.verification()
        result['experiment_history']=[]
        result['genuine_evaluation']='DISABLED'
    elif part=='history':
        result[part]=r[part]
        if q.cross_task_id:
            result['checkpoint']=saved_history(q.evidence_id,q.cross_task_id)
    else:
        fields={None:['findings','issues'],'findings':['findings','contradictions'],
                'hypotheses':['hypotheses','relations','priorDrafts'],
                'explanations':['explanations','rejected','dependencies','contradictions']}
        result.update({k:r[k] for k in fields.get(part,[part])})
    return result


"""Single bounded local call from the V7 stdio server. No web application startup."""
import sys
import os
import json
import re
from pathlib import Path


def fence(event, args):
    if event.startswith('socket.') or event in {'subprocess.Popen','os.system','os.startfile','os.exec','os.spawn'}:
        raise PermissionError('Local operations only')
    if event=='open' and isinstance(args[0],str) and Path(args[0]).name.lower().startswith('.env'):
        raise PermissionError('Environment files disabled')


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise RuntimeError()
    sys.addaudithook(fence)
    base=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(base))
    os.environ['INTRADAY_OFFLINE_MODE']='1'
    os.environ.pop('INTRADAY_RESEARCH_TASK_ROOT',None)
    from app import research_tools as tools, research_tool_audit as audit
    from app import offline_research as briefs,evidence_admission as gate
    message=json.loads(sys.stdin.buffer.read(23000),object_pairs_hook=gate.unique_fields)
    flags=set(sys.argv[1:])
    for flag in flags:
        if re.fullmatch(r'--test-run=[0-9a-f]{32}',flag):
            temp=base.parents[1]/'Research_Audit'/'Personal_Research_MVP'/'Milestone_04A'/('test_'+flag.split('=')[1])
            audit.safe_directory(temp)
            audit.STORE=temp/'audit'
            briefs.TASK_STORE_PATH=temp/'tasks'
            gate.DEMO_ROOT=temp/'fixtures'
            audit.safe_directory(gate.DEMO_ROOT)
        elif flag not in {'--allow-demo','--allow-history','--allow-save'}:
            raise ValueError()
    if message=={'op':'catalog'}:
        return [{k:v for k,v in spec.items() if k!='policy'} for spec in tools.contracts()]
    if set(message) not in ({'name','arguments'},{'name','arguments','ephemeral'}):
        raise ValueError()
    grants=frozenset(k.removeprefix('--allow-') for k in flags if k.startswith('--allow-'))
    result=tools.invoke(message['name'],message['arguments'],grants,message.get('ephemeral'))
    return result


if __name__=='__main__':
    try:
        sys.stdout.buffer.write(json.dumps(main(),ensure_ascii=False,separators=(',',':')).encode())
    except Exception:
        sys.exit(1)

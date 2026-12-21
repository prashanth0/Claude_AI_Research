'use strict';
// V7 local stdio endpoint. MCP framing, initialization and negotiation use the installed official SDK.
const path = require('node:path');
const {createRequire} = require('node:module');
const {spawnSync} = require('node:child_process');
const net = require('node:net');
const blocked = () => { throw new Error('Local stdio only'); };
net.Socket.prototype.connect = blocked;
net.Server.prototype.listen = blocked;
require('node:dgram').createSocket = blocked;
globalThis.fetch = blocked;
const backend = path.resolve(__dirname,'..');
const appRequire = createRequire(path.resolve(backend,'../frontend/package.json'));
const {Server} = appRequire('@modelcontextprotocol/sdk/server/index.js');
const {StdioServerTransport} = appRequire('@modelcontextprotocol/sdk/server/stdio.js');
const {CallToolRequestSchema, ListToolsRequestSchema, ErrorCode, McpError} = appRequire('@modelcontextprotocol/sdk/types.js');
const flags = process.argv.slice(2);
const testRuns = flags.filter(s => /^--test-run=[a-f0-9]{32}$/.test(s));
if (testRuns.length>1 || flags.length>4 ||
    flags.some(s=> !['--allow-demo','--allow-save','--allow-history',...testRuns].includes(s))) process.exit(2);
const python = path.join(backend,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const worker = path.join(__dirname,'worker.py');
const childEnv = {};
for(const key of ['SystemRoot','WINDIR']) if(process.env[key]) childEnv[key] = process.env[key];
function run(message) {
    const input = JSON.stringify(message);
    if (Buffer.byteLength(input)>16384) return error('LIMIT_EXCEEDED');
    const child=spawnSync(python,['-I','-B',worker,...flags],{
        input,encoding:'utf8',shell:false,windowsHide:true,timeout:15000,maxBuffer:262144,cwd:backend,env:childEnv
    });
    if(child.error || child.status!==0) return error(child.error?.code==='ETIMEDOUT'?'LIMIT_EXCEEDED':'INTERNAL_ERROR');
    try { return JSON.parse(child.stdout); } catch { return error('INTERNAL_ERROR'); }
}
function error(code) {
    return {status:'ERROR',code,synthetic:false,message:'Local tool unavailable or request outside limits.'};
}
async function main(){
    const catalog=run({op:'catalog'});
    if(!Array.isArray(catalog) || catalog.length!==7) throw new Error('Catalog unavailable');
    const server=new Server({name:'v7-local-research',version:'0.4.0'},{capabilities:{tools:{listChanged:false}}});
    let ready=false, calls=0;
    server.oninitialized=()=>{ready=true;};
    function requireInit() {
        if(!ready) throw new McpError(ErrorCode.InvalidRequest,'Initialize first');
    }
    server.setRequestHandler(ListToolsRequestSchema,() => {
        requireInit();
        return {tools:catalog};
    });
    let ephemeral=null;
    server.setRequestHandler(CallToolRequestSchema,({params})=>{
        requireInit();
        const args=params.arguments??{};
        const bound=params.name==='verify_research_citations' && ephemeral &&
          args.task_id===ephemeral.task_id ? {name:params.name,arguments:args,ephemeral} : null;
        const out = ++calls>100 || params.task ? error('LIMIT_EXCEEDED') :
            run(bound || {name:params.name,arguments:args});
        if(params.name==='generate_research_brief' && out.status==='OK' &&
           out.ephemeral===true && typeof out.task_id==='string' &&
           typeof out.ephemeral_sha256==='string'){
          ephemeral={task_id:out.task_id,arguments:args,brief_sha256:out.ephemeral_sha256};
        } else if(bound) {
          ephemeral=null;
        }
        return {isError:out.status==='ERROR',structuredContent:out,
                content:[{type:'text',text:JSON.stringify(out)}]};
    });
    const transport=new StdioServerTransport(process.stdin, process.stdout, {maxBufferSize:65536});
    process.stdin.once('end',()=>server.close().catch(()=>{process.exitCode=1;}));
    await server.connect(transport);
}
main().catch(()=>{process.stderr.write('V7 local MCP startup failed. Check the local SDK and backend environment.\n');process.exitCode=1;});

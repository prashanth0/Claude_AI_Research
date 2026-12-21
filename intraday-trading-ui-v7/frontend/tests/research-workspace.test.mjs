import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
const source=fs.readFileSync(new URL('../src/app/research-workspace.component.ts',import.meta.url),'utf8');
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`;
function setup(){
 const requests=[]; const stream=()=>({subscribe(observer){const r={observer,cancelled:false};requests.push(r);return {unsubscribe(){r.cancelled=true}}}});
 const api={researchHistory:stream,offlineResearchTask:stream};
 const exports={}; const noop=()=>()=>{};
 const modules={'@angular/core':{Component:noop,Input:noop,inject:()=>api},'@angular/common':{},'@angular/forms':{},rxjs:{forkJoin:stream},'./api.service':{ApiService:class{}}};
 const result=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,experimentalDecorators:true},reportDiagnostics:true});
 assert.equal(result.diagnostics.length,0);vm.runInNewContext(result.outputText,{exports,require:n=>modules[n]});
 return {c:new exports.ResearchWorkspaceComponent(),requests};
}
const row=n=>({task_id:id(n),instrument:'RELIANCE-EQ',domain:'fundamental_analysis'});
const history=(tasks=[row(1),row(2),row(3)])=>({status:'OK',synthetic:false,tasks});
const report=n=>({task_id:id(n),status:'COMPLETED',execution_mode:'OFFLINE_LOCAL_ONLY',instrument:'RELIANCE-EQ',requested_domains:['fundamental_analysis'],brief:{include_synthetic:false}});
test('objective length rejects request',()=>{const {c,requests}=setup();c.objective='ab';c.search();assert.equal(requests.length,0);assert.match(c.error,/3 to 100/)});
test('history rejects mismatched scope and duplicate IDs',()=>{const {c,requests}=setup();c.search();requests[0].observer.next(history([{...row(1),domain:'wrong'}]));assert.equal(c.history,null);c.search();requests[1].observer.next(history([row(1),row(1)]));assert.equal(c.history,null)});
test('reset invalidates late history response',()=>{const {c,requests}=setup();c.search();c.reset();assert.equal(requests[0].cancelled,true);requests[0].observer.next(history());assert.equal(c.history,null)});
test('only known IDs, maximum two, matching reports',()=>{const {c,requests}=setup();c.search();requests[0].observer.next(history());c.select(id(9),true);c.select(id(1),true);c.select(id(2),true);c.select(id(3),true);assert.equal(c.selected.join(','),`${id(1)},${id(2)}`);c.open();requests[1].observer.next([report(1),report(2)]);assert.equal(c.reports.length,2)});
test('wrong mode or task identity fails closed',()=>{const {c,requests}=setup();c.search();requests[0].observer.next(history());c.select(id(1),true);c.open();requests[1].observer.next([{...report(1),brief:{include_synthetic:true}}]);assert.equal(c.reports.length,0);c.open();requests[2].observer.next([report(2)]);assert.equal(c.reports.length,0)});
test('destroy invalidates pending comparison',()=>{const {c,requests}=setup();c.search();requests[0].observer.next(history());c.select(id(1),true);c.open();c.ngOnDestroy();requests[1].observer.next([report(1)]);assert.equal(c.reports.length,0)});
test('request error clears busy state',()=>{const {c,requests}=setup();c.search();requests[0].observer.error();assert.equal(c.busy,false);assert.match(c.error,/unavailable/)});

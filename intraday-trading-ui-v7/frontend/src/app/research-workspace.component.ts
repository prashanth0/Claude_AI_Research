import {Component,Input,OnDestroy,inject} from '@angular/core';
import {CommonModule} from '@angular/common';
import {FormsModule} from '@angular/forms';
import {Subscription,forkJoin} from 'rxjs';
import {ApiService,OfflineResearchOptions,OfflineResearchResponse,ResearchHistory} from './api.service';
@Component({selector:'app-research-workspace',standalone:true,imports:[CommonModule,FormsModule],templateUrl:'./research-workspace.component.html'})
export class ResearchWorkspaceComponent implements OnDestroy {
 @Input({required:true}) options!:OfflineResearchOptions;
 private api=inject(ApiService); private sub?:Subscription; private generation=0;
 instrument='RELIANCE-EQ'; domain='fundamental_analysis'; synthetic=false; objective='';
 history:ResearchHistory|null=null; reports:OfflineResearchResponse[]=[]; selected:string[]=[]; busy=false; error='';
 reset(){this.generation++;this.sub?.unsubscribe();this.history=null;this.reports=[];this.selected=[];this.busy=false;this.error='';}
 search(){this.reset();const q=this.objective.trim();if(q&&(q.length<3||q.length>100)){this.error='Search must contain 3 to 100 characters.';return;}const generation=this.generation;this.busy=true;this.sub=this.api.researchHistory(this.instrument,this.domain,this.synthetic,q).subscribe({next:r=>{if(generation!==this.generation)return;this.busy=false;if(r.status!=='OK'||r.synthetic!==this.synthetic||!Array.isArray(r.tasks)||r.tasks.some(t=>t.instrument!==this.instrument||t.domain!==this.domain||!/^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/.test(t.task_id))||new Set(r.tasks.map(t=>t.task_id)).size!==r.tasks.length){this.error='History scope mismatch.';return;}this.history=r;},error:()=>{if(generation!==this.generation)return;this.busy=false;this.error='History unavailable. Review evidence readiness.';}});}
 select(id:string,checked:boolean){if(this.busy||!this.history?.tasks.some(t=>t.task_id===id)|| (checked&&!this.selected.includes(id)&&this.selected.length>=2))return;this.reports=[];this.selected=checked?[...this.selected.filter(x=>x!==id),id].slice(-2):this.selected.filter(x=>x!==id);}
 open(){if(this.busy||!this.selected.length)return;this.reports=[];this.error='';this.busy=true;const ids=[...this.selected];const generation=++this.generation;this.sub=forkJoin(ids.map(id=>this.api.offlineResearchTask(id))).subscribe({next:rows=>{if(generation!==this.generation)return;this.busy=false;if(rows.length!==ids.length||rows.some((r,i)=>r.task_id!==ids[i]||r.status!=='COMPLETED'||r.execution_mode!=='OFFLINE_LOCAL_ONLY'||r.instrument!==this.instrument||r.brief.include_synthetic!==this.synthetic||!r.requested_domains.includes(this.domain))){this.error='Report scope mismatch.';return;}this.reports=rows;},error:()=>{if(generation!==this.generation)return;this.busy=false;this.error='Report unavailable or evidence changed. Search again.';}});}
 ngOnDestroy(){this.reset();}
}

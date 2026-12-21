import {Component,EventEmitter,Input,Output,inject} from '@angular/core';
import {CommonModule} from '@angular/common';
import {FormsModule} from '@angular/forms';
import {HttpClient} from '@angular/common/http';

interface Scenario {scene:string;issuer:string}
interface Edge {left:string;right:string;type:string;available:string;citations:string[]}
interface RecordNode {id:string;label:string;version:number}
interface Claim {topic:string;observations:string[];citations:string[]}
interface Explanation {topic:string;status:string;mechanism:string;support:string[];contradictions:string[];citations:string[];falsification:string;alternatives:string[]}
interface Candidate {id:string;question:string;version:number;citations:string[];validation:object;contradictory:string[];requires:string[]}
interface ValidationFixture {
 fixture:string;status:string;classification:string;sample_count?:number;
 holdout_correlation?:number|null;holdout_interval?:number[]|null;holdout_sample_count?:number;
 gross_return?:number|null;net_return?:number|null;limitation?:string;rejected?:boolean;reason?:string;
}
interface ValidationFramework {
 classification:string;genuine_evaluation:string;status:string;fixtures:ValidationFixture[];limitations:string[];
}
export interface CrossReport {
 selection:string;issuer:string;cutoff:string;fingerprint:string;status:string;sessions:number;
 readiness:Record<string,string>;issues:string[];evidence:Record<string,unknown>;
 plan:{objective:string;priorities:string[];revision:{trigger:string;additional:string[]};calculations:string[]};
 graph:{nodes:RecordNode[];edges:Edge[];sources:object};findings:Claim[];
 explanations:Explanation[];contradictions:{kind:string;text:string;citations:string[]}[];
 gaps:{severity:string;missing:string;why:string;id:string}[];hypotheses:Candidate[];dependencies:object;
 history:{trace:{operation:string;topic:string}[];verified:string[]};relations:object[];rejected:object[];
 validation_framework:ValidationFramework;validation_status:string;genuine_evaluation:string;experiment_history:object[];
}
@Component({selector:'cross-lab',standalone:true,imports:[CommonModule,FormsModule],styles:[`
:host{display:block;margin:16px 0;overflow-wrap:anywhere}
section{border:1px solid #7894a566;padding:18px;border-radius:12px}
h3,h4{margin:6px 0 10px} small{letter-spacing:.06em}
nav,.chips{display:flex;flex-wrap:wrap;gap:8px;align-items:end}
label{display:grid;gap:4px;font-size:13px;max-width:100%}
select,input,button{padding:8px;border-radius:6px;border:1px solid #7894a588;background:inherit;color:inherit;min-width:0}
option{color:#132e40;background:white}button{background:#116761;color:white;cursor:pointer}
.chips span{background:#39a58f18;padding:5px 10px;border-radius:5px;font-size:13px}
article{margin:12px 0;border-left:3px solid #319888;padding:6px 12px}
.challenge{border-color:#c98a30}details{padding:9px 0;border-bottom:1px solid #8295ad44}
summary{cursor:pointer;font-weight:600}pre,.scroll{overflow:auto;max-height:330px}
pre{white-space:pre-wrap;font-size:12px}table{width:100%;text-align:left;font-size:13px}
td,th{padding:6px;vertical-align:top;border-bottom:1px solid #8295ad44}
th{position:sticky;top:0;background:#18445a;color:white}
`],template:`
<section>
<small>FICTIONAL EVIDENCE · SCRIPTED RESEARCH</small>
<h3>{{saved?'Saved cross-domain investigation':'Cross-domain investigation'}}</h3>
<nav *ngIf="!saved">
<label>Research scope<select [(ngModel)]="enabled" (change)="toggle()"><option [ngValue]="false">Choose scope</option><option [ngValue]="true">Cross-domain research</option></select></label>
<ng-container *ngIf="enabled && cases.length">
<label>Instrument<select [(ngModel)]="issuer" (change)="issuerChanged()"><option *ngFor="let i of issuers">{{i}}</option></select></label>
<label>Scenario<select [(ngModel)]="scene" (change)="reset()"><option *ngFor="let s of filtered">{{s.scene}}</option></select></label>
<label>Horizon<select [(ngModel)]="width" (change)="reset()"><option value="5">5 sessions</option><option value="3">3 sessions</option></select></label>
<label>Evidence cutoff<select [(ngModel)]="cut" (change)="reset()"><option *ngFor="let c of cuts" [value]="c[0]">{{c[1]}}</option></select></label>
<label>Objective<select [(ngModel)]="objective" (change)="reset()"><option *ngFor="let o of goals" [value]="o[0]">{{o[1]}}</option></select></label>
<button type="button" (click)="inspect()">Investigate</button>
</ng-container></nav>
<p role="status" *ngIf="message">{{message}}</p>
<p *ngIf="enabled && agent">The selected investigation travels with the simulated task.</p>
<ng-container *ngIf="saved || preview as r">
<article><b>{{r.plan.objective}}</b><p>{{r.selection}} · {{r.cutoff}} · {{r.status}}</p>
<div class="chips"><span *ngFor="let d of r.readiness | keyvalue">{{d.key}} · {{d.value}}</span></div>
<p>Investigation plan · {{r.plan.priorities.join(' → ')}}</p>
Plan revision · {{r.plan.revision.trigger}} · {{r.plan.revision.additional.join(', ') || 'Review source dependencies'}}
<p *ngFor="let issue of r.issues">{{issue}}</p></article>
<h4>Observed facts</h4>
<div class="scroll"><table><tr><th>Domain</th><th>Measurements</th><th>Sources</th></tr>
<tr *ngFor="let f of r.findings"><td>{{f.topic}}</td><td><div *ngFor="let k of f.observations">{{k}} · {{r.evidence[k] | json}}</div></td><td>{{f.citations.join(', ')}}</td></tr></table></div>
<article class="challenge" *ngFor="let c of r.contradictions">{{c.kind}} · {{c.text}}<br><small>{{c.citations.join(', ')}}</small></article>
<details><summary>Evidence relationships · {{r.graph.edges.length}} links</summary>
<label>Filter by endpoint or relationship<input [(ngModel)]="filter" type="search"></label>
<div class="scroll"><table><tr><th>From</th><th>Relationship</th><th>To</th><th>Available</th><th>Citations</th></tr>
<tr *ngFor="let e of edges(r)"><td>{{labels.get(e.left)}}</td><td>{{e.type}}</td><td>{{labels.get(e.right)}}</td><td>{{e.available}}</td><td>{{e.citations.join(', ')}}</td></tr></table></div></details>
<details><summary>Shared inputs and evidence dependencies</summary><pre>{{r.dependencies | json}}</pre></details>
<h4>Competing explanations · interpretations only</h4>
<details *ngFor="let x of r.explanations"><summary>{{x.topic}} · {{x.mechanism}} · {{x.status}}</summary>
<p>Support · {{x.support.join(', ') || 'Unavailable'}}</p><p>Challenges · {{x.contradictions.join(', ') || 'None recorded'}}</p>
<p>Alternatives · {{x.alternatives.join(', ')}}</p>{{x.falsification}}<p>{{x.citations.join(', ')}}</p></details>
<details><summary>Rejected explanations</summary><pre>{{r.rejected | json}}</pre></details>
<h4>Missing evidence · {{r.gaps.length}} gaps</h4>
<p *ngFor="let g of r.gaps">{{g.severity}} · {{g.missing}} <small>{{g.id}}</small></p>
<h4>{{r.hypotheses.length}} unvalidated hypotheses</h4>
<details *ngFor="let h of r.hypotheses"><summary>{{h.question}}</summary>
<p>Version {{h.version}} · {{h.id}}</p>{{h.citations.join(', ')}}
<p>Challenges · {{h.contradictory.join(', ') || 'None recorded'}}</p>
<p>Required evidence · {{h.requires.join(', ')}}</p>
<b>Proposed validation method</b><pre>{{h.validation | json}}</pre></details>
<details><summary>Related questions and validation proposals</summary><pre>{{r.relations | json}}</pre></details>
<h4>Empirical validation readiness · {{r.validation_status}}</h4>
<p>Genuine evaluation · {{r.genuine_evaluation}}. No real historical dataset is admitted or evaluated.</p>
<p>Experiment history · {{r.experiment_history.length}} synthetic experiments recorded in this checkpoint.</p>
<details><summary>{{r.validation_framework.status}} · {{r.validation_framework.fixtures.length}} synthetic verification fixtures</summary>
<table><tr><th>Fixture</th><th>Status</th><th>Holdout association</th><th>Gross / net</th><th>Result</th></tr>
<tr *ngFor="let v of r.validation_framework.fixtures">
<td>{{v.fixture}}</td><td>{{v.status}}</td>
<td>{{v.holdout_correlation === undefined ? 'Not applicable' : (v.holdout_correlation | number:'1.3-3')}}<small *ngIf="v.holdout_sample_count"> · n={{v.holdout_sample_count}}</small></td>
<td>{{v.gross_return | percent:'1.2-2'}} / {{v.net_return | percent:'1.2-2'}}</td>
<td>{{v.rejected ? v.reason : v.limitation}}</td></tr></table>
<p *ngFor="let limitation of r.validation_framework.limitations">{{limitation}}</p></details>
<details><summary>Research history · {{r.history.trace.length}} steps</summary>
<ol><li *ngFor="let s of r.history.trace">{{s.operation}} {{s.topic}}</li></ol><pre>{{r.plan | json}}</pre></details>
<details><summary>{{r.history.verified.length}} verified source references</summary><pre>{{r.graph.sources | json}}</pre></details>
<p>Graph SHA-256 · {{r.fingerprint}}</p>
</ng-container>
</section>`})
export class CrossLabComponent {
 @Input() saved?:CrossReport;
 @Input() agent=false;
 @Output() selection=new EventEmitter<string|undefined>();
 private http=inject(HttpClient);
 private url='http://'+location.hostname+':8000/api/research-agent/fictional-cross/';
 enabled=false;cases:Scenario[]=[];issuer='Divergence';scene='Cash';width='5';cut='full';objective='Discover';
 cuts:string[][]=[];goals:string[][]=[];filter='';labels=new Map<string,string>();
 preview?:CrossReport;message='';private current?:CrossReport;private query='';private rows:Edge[]=[];
 edges(r:CrossReport){
   const q=this.filter.trim().toLowerCase();
   if(this.current!==r || this.query!==q){
     this.labels=new Map(r.graph.nodes.map(n=>[n.id,n.label+' v'+n.version]));
     this.rows=r.graph.edges.filter(e=>[this.labels.get(e.left),e.type,this.labels.get(e.right)].join(' ').toLowerCase().includes(q));
     this.current=r;this.query=q;
   }
   return this.rows;
 }
 get issuers(){return [...new Set(this.cases.map(c=>c.issuer))]}
 get filtered(){return this.cases.filter(c=>c.issuer===this.issuer)}
 get key(){return ['CROSS',this.scene,this.width,this.cut,this.objective].join('_')}
 reset(){this.preview=undefined;this.filter='';this.message='';this.selection.emit(this.enabled && this.cases.length?this.key:undefined)}
 issuerChanged(){this.scene=this.filtered[0].scene;this.reset()}
 toggle(){
   this.reset();
   if(this.enabled && !this.cases.length)this.http.get<{cases:Scenario[],cuts:Record<string,string>,objectives:Record<string,string>}>(this.url+'CROSS_CATALOG').subscribe({
      next:r=>{this.cases=r.cases;this.cuts=Object.entries(r.cuts).reverse();this.goals=Object.entries(r.objectives).reverse();this.reset()},
      error:()=>this.message='Cross-domain catalog unavailable.'});
 }
 inspect(){
   this.reset();const key=this.key;this.message='Checking evidence…';
   this.http.get<CrossReport>(this.url+key).subscribe({
     next:r=>{if(this.enabled && this.key===key){this.preview=r;this.message=''}},
     error:()=>{if(this.key===key)this.message='Cross-domain evidence unavailable.'}});
 }
}

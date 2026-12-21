import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, EventEmitter, Input, Output, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';

interface Scenario {issuer:string; scenario:string}
interface Frame {
  complete:boolean; first:string; beforePct:string; afterPct:string; gapPct:string|null;
  volumeRatio:string|null; volatility:string; beforeVolPct:string; afterVolPct:string;
  excessPP:{Benchmark:string;Sector:string}; citations:string[];
  bars:{end:string;close:string;volume:number}[];
}
export interface EventReport {
  issuer:string; cutoff:string; window:number; status:string; quality:string; independent:string[];
  duplicates:number; conflicts:string[]; missing:string[]; limitations:string[]; fingerprint:string;
  timeline:{available:string; published:string; occurred:string; announced:string; session:string;
    category:string; subtype:string; status:string; headline:string; quality:string; source:string;
    document:string; origin:string; role:string; revision:string; citation:string; relevance:string;
    amount:string|null; unit:string; ex_date:string; record:string; effective:string; authenticity:string;
    links:string[][]; management:string[]; claims:string[]; opinions:string[]; forecasts:string[]}[];
  technical:Record<string,Frame>;
  financial:{label?:string;value:string;period:string;context:Record<string,string>;citations:string[]};
  findings:{support:string[];alternatives:string[];citations:string[]}[];
  hypotheses:{status:string;question:string;validation:string;falsification:string;confounders:string[]}[];
  catalog:Record<string,{source:string;available:string;fingerprint:string}>;
}

@Component({selector:'event-lab',standalone:true,imports:[FormsModule,CommonModule],
styles:[`
:host{display:block;margin:16px 0;min-width:0}
section{border:1px solid #8295ad66;padding:18px;border-radius:14px;overflow-wrap:anywhere}
nav{display:flex;flex-wrap:wrap;gap:12px;align-items:end} label{display:grid;gap:5px;font-size:12px}
select,button{padding:9px;border:1px solid #8093a8;border-radius:7px}
button{background:#116761;color:white;cursor:pointer}
article{border-left:3px solid #389d91;padding:6px 14px;margin:12px 0}
small{opacity:.85}summary{cursor:pointer;font-weight:600;padding:8px 0}
aside{padding:10px;border-left:3px solid #c98a30;margin:8px 0}
svg{max-width:420px;width:100%;display:block;background:#8399ab0d;border-radius:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:12px}
.grid div{padding:12px;border:1px solid #8295ad55;border-radius:10px;font-size:13px}
`],
template:`
<section>
<small>FICTIONAL EVIDENCE · LOCAL RESEARCH</small>
<h3>{{saved?'Saved event research':'News and announcements'}}</h3>
<nav *ngIf="!saved">
<label>Domain<select [(ngModel)]="enabled" (change)="toggle()">
<option [ngValue]="false">Choose domain</option><option [ngValue]="true">News and events</option></select></label>
<ng-container *ngIf="enabled && cases.length">
<label>Fictional company<select [(ngModel)]="issuer" (change)="changeIssuer()"><option *ngFor="let i of issuers">{{i}}</option></select></label>
<label>Event scenario<select [(ngModel)]="scene" (change)="reset()"><option *ngFor="let c of filtered">{{c.scenario}}</option></select></label>
<label>Window each side<select [(ngModel)]="width" (change)="reset()"><option value="5">5 bars</option><option value="2">2 bars</option></select></label>
<label>Evidence cutoff<select [(ngModel)]="cut" (change)="reset()">
<option value="full">14 Mar 2025 · 11:00 IST</option><option value="opening">Release + 30 seconds</option><option value="initial">Release + 1 hour</option>
</select></label>
<button type="button" (click)="inspect()">Investigate event</button>
</ng-container></nav>
<p *ngIf="enabled">{{agent?'Run a fictional routing simulation to save this selection.':'Preview only. Save through Research Agent.'}} Cutoffs end at the fictional calendar boundary.</p>
<p role="status">{{message}}</p>
<ng-container *ngIf="saved || preview as r">
<h4>{{r.issuer}} · {{r.status}} · {{r.window}} bars each side</h4>
<small>{{r.cutoff}} · {{r.quality}} · {{r.independent.length}} matching original sources · {{r.duplicates}} exact duplicates</small>
<article *ngFor="let t of r.timeline">
<small>{{t.available}} · {{t.session}} · {{t.revision}} · {{t.citation}}</small>
<p><b>{{t.headline}}</b> {{t.amount}} {{t.amount?t.unit:''}}</p>
{{t.category}} / {{t.subtype}} · {{t.status}} · {{t.relevance}} · {{t.source || 'Unknown source'}} · {{t.quality}}
<details><summary>Timing and source</summary>
<p>Occurred {{t.occurred}} · Announced {{t.announced || 'unknown'}} · Published {{t.published}}</p>
<p *ngIf="t.ex_date">Ex-date {{t.ex_date}} · Record {{t.record}} · Effective {{t.effective}}</p>
<p>{{t.authenticity}} · {{t.role}} · Origin {{t.origin}}</p>
<p *ngFor="let l of t.links">{{l.join(' · ')}}</p>
<p *ngIf="t.management.length">Management · {{t.management.join(', ')}}</p>
<p *ngIf="t.claims.length">Reported claims · {{t.claims.join(', ')}}</p>
<p *ngIf="t.opinions.length">Opinions · {{t.opinions.join(', ')}}</p>
<p *ngIf="t.forecasts.length">Forecasts · {{t.forecasts.join(', ')}}</p>
</details></article>
<aside *ngFor="let c of r.conflicts">{{c}}</aside>
<p *ngFor="let g of r.missing">{{g}}</p>
<ng-container *ngIf="r.technical['minute'] as m">
<figure *ngIf="m.complete">
<svg viewBox="0 0 320 112" role="img" aria-label="Completed closes and volume with release boundary">
<line [attr.x1]="marker(r.window)" [attr.x2]="marker(r.window)" y1="3" y2="109" stroke="#ca8332" stroke-width="2" stroke-dasharray="4 3"/>
<polyline [attr.points]="points(m)" fill="none" stroke="#20968b" stroke-width="2"/>
<rect *ngFor="let b of m.bars;index as i" [attr.x]="12+296*i/(m.bars.length-1)-6" [attr.y]="106-height(m,b.volume)" [attr.height]="height(m,b.volume)" width="12" fill="#668ab7">
<title>{{b.end}} · INR {{b.close}} · {{b.volume}} shares</title></rect>
</svg>
<figcaption>Minute closes (INR) and volume · dashed line separates pre-release and post-release bars</figcaption>
</figure></ng-container>
<div class="grid"><div *ngFor="let item of r.technical|keyvalue">
<b>{{item.key}} · first close {{item.value.first}}</b>
<ng-container *ngIf="item.value.complete; else pending">
<p>Before {{item.value.beforePct}}% · After {{item.value.afterPct}}%</p>
<p *ngIf="item.value.gapPct!==null">Opening gap {{item.value.gapPct}}%</p>
<p>Volume ratio {{item.value.volumeRatio??'unavailable'}} · Volatility {{item.value.volatility}} ({{item.value.beforeVolPct}}% to {{item.value.afterVolPct}}%)</p>
<p>Benchmark {{item.value.excessPP.Benchmark}} pp · Sector {{item.value.excessPP.Sector}} pp</p>
<small>{{item.value.citations.join(' · ')}}</small></ng-container>
<ng-template #pending><p>Window incomplete</p></ng-template></div></div>
<article *ngIf="r.financial.label"><b>{{r.financial.label}} · {{r.financial.value}}</b>
<p>Period ending {{r.financial.period}} · <span *ngFor="let c of r.financial.context|keyvalue">{{c.key}} {{c.value}} · </span></p>
<small>{{r.financial.citations.join(' · ')}}</small></article>
<p *ngFor="let f of r.findings">{{f.support.join(' · ')}}<br>Other explanations include {{f.alternatives.join(', ')}}.</p>
<p *ngFor="let h of r.hypotheses"><b>{{h.status}}</b> · {{h.question}} {{h.validation}} Falsification · {{h.falsification}}</p>
<p>{{r.limitations.join(' ')}}</p>
<details><summary>Supporting citations</summary>
<p *ngFor="let c of r.catalog|keyvalue">{{c.key}} · {{c.value.source}} · {{c.value.available}}<br><small>{{c.value.fingerprint}}</small></p></details>
<small>Event report SHA-256 · {{r.fingerprint}}</small>
</ng-container></section>`})
export class EventLabComponent {
 @Input() saved?:EventReport;
 @Input() agent=false;
 @Output() selection=new EventEmitter<string|undefined>();
 private http=inject(HttpClient);
 private url='http://'+location.hostname+':8000/api/research-agent/fictional-events/';
 enabled=false; cases:Scenario[]=[]; issuer='Rise'; scene='Growth'; width='5'; cut='full';
 message=''; preview?:EventReport;
 get issuers(){return [...new Set(this.cases.map(c=>c.issuer))]}
 get filtered(){return this.cases.filter(c=>c.issuer===this.issuer)}
 get key(){return ['EVT',this.scene,this.width,this.cut].join('_')}
 reset(){this.preview=undefined;this.message='';this.selection.emit(this.enabled && this.cases.length?this.key:undefined)}
 changeIssuer(){this.scene=this.filtered[0].scenario;this.reset()}
 toggle(){
   this.reset();
   if(this.enabled && !this.cases.length){
     this.http.get<{cases:Scenario[]}>(this.url+'EVT_CATALOG').subscribe({
       next:r=>{this.cases=r.cases;this.reset()},error:()=>this.message='Event catalog unavailable.'});
   }
 }
 inspect(){
   this.reset();const key=this.key;this.message='Checking evidence…';
   this.http.get<EventReport>(this.url+key).subscribe({
     next:r=>{if(this.enabled && this.key===key){this.preview=r;this.message=''}},
     error:()=>{if(this.key===key)this.message='Event evidence unavailable.'}});
 }
 marker(n:number){return 12+296*(n+.5)/(2*n)}
 height(m:Frame,v:number){return 30*v/Math.max(1,...m.bars.map(b=>b.volume))}
 points(m:Frame){
   const ys=m.bars.map(b=>+b.close),lo=Math.min(...ys),range=Math.max(...ys)-lo;
   return ys.map((y,i)=>[12+296*i/(ys.length-1),range?62-52*(y-lo)/range:36].join(',')).join(' ');
 }
}

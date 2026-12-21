import {CommonModule} from '@angular/common';
import {HttpClient} from '@angular/common/http';
import {Component,EventEmitter,Input,Output,inject} from '@angular/core';
import {FormsModule} from '@angular/forms';

interface Scenario {issuer:string;scene:string}
interface Sector {companyDailyPct:string[];dailyPct:string[]}
export interface ExternalReport {
  issuer:string; selection:string; cutoff:string; window:number; dates:string[]; coverage:string;
  readiness:Record<string,string>; conflicts:string[]; missing:string[]; limitations:string[];
  panels:Record<string,object>&{sector?:Sector};context:Record<string,unknown>;
  exposures:{entity:string;type:string;target:string;degree:string;uncertainty:string;effective:string;citations:string[]}[];
  findings:{text:string;available:string;calculations:object;citations:string[];alternatives:string[];missing:string[]}[];
  hypotheses:{question:string;status:string;validation:string;scope:string;falsification:string;citations:string[]}[];
  catalog:Record<string,{available:string;source:string;fingerprint:string;rows:object}>;fingerprint:string;
}

@Component({selector:'external-lab',standalone:true,imports:[CommonModule,FormsModule],
styles:[`
:host{display:block;margin:16px 0;min-width:0}
section{border:1px solid #8295ad66;padding:18px;border-radius:14px;overflow-wrap:anywhere}
nav{display:flex;flex-wrap:wrap;gap:12px;align-items:end}label{display:grid;gap:5px;font-size:12px}
select,button{padding:9px;border:1px solid #8093a8;border-radius:7px}
button{background:#116761;color:white;cursor:pointer}
small{opacity:.85}summary{cursor:pointer;font-weight:600;padding:8px 0}
article{border-left:3px solid #389d91;padding:6px 14px;margin:12px 0}
aside{padding:6px 12px;border-left:3px solid #c98a30;margin:8px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr));gap:10px;margin:12px 0}
.grid details{padding:8px 12px;border:1px solid #8295ad55;border-radius:10px;font-size:13px}
svg{max-width:560px;width:100%;display:block;background:#8399ab0d;border-radius:8px}
dl{display:grid;grid-template-columns:1fr 1fr;gap:5px;margin:6px 0}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
pre{white-space:pre-wrap;overflow:auto;max-height:260px}
`],template:`
<section>
<small>FICTIONAL EVIDENCE · EXTERNAL CONTEXT</small>
<h3>{{saved?'Saved external research':'Sector, economy and global markets'}}</h3>
<nav *ngIf="!saved">
<label>Research scope<select [(ngModel)]="enabled" (change)="toggle()"><option [ngValue]="false">Choose scope</option><option [ngValue]="true">External research</option></select></label>
<ng-container *ngIf="enabled && cases.length">
<label>Fictional issuer<select [(ngModel)]="issuer" (change)="issuerChanged()"><option *ngFor="let i of issuers">{{i}}</option></select></label>
<label>Scenario<select [(ngModel)]="scene" (change)="reset()"><option *ngFor="let s of filtered">{{s.scene}}</option></select></label>
<label>Horizon<select [(ngModel)]="width" (change)="reset()"><option value="5">5 sessions</option><option value="3">3 sessions</option></select></label>
<label>Evidence through<select [(ngModel)]="cut" (change)="reset()"><option value="full">14 Mar 2025 · 11:00 IST</option><option value="early">7 Mar 2025 · 11:00 IST</option></select></label>
<button type="button" (click)="inspect()">Compare evidence</button>
</ng-container></nav>
<p *ngIf="enabled">{{agent?'Save with the fictional routing simulation.':'Preview only. Save through Research Agent.'}}</p>
<p role="status">{{message}}</p>
<ng-container *ngIf="saved || preview as r">
<h4>{{r.issuer}} · {{r.coverage}} · {{r.window}} sessions</h4>
<small>{{r.cutoff}} · {{r.selection}}</small>
<figure *ngIf="r.panels.sector as s">
<svg viewBox="0 0 380 130" role="img" aria-label="Company and equal-weighted sector daily returns in percent">
<line x1="6" y1="57" x2="374" y2="57" stroke="#8598ad"/>
<ng-container *ngFor="let a of s.dailyPct;index as i">
<rect *ngFor="let v of [s.companyDailyPct[i],a];index as j" [attr.x]="(i+.5)*380/r.window-16+j*17"
[attr.y]="+v>0?57-height(s,v):57" width="15" [attr.height]="height(s,v)" [attr.fill]="j?'#668ab7':'#20968b'">
<title>{{j?'Sector':r.issuer}} {{v}}%</title></rect>
<text [attr.x]="(i+.5)*380/r.window" y="122" text-anchor="middle" fill="currentColor" font-size="10">{{r.dates[i+1].slice(5)}}</text>
</ng-container></svg>
<figcaption>Daily return (%) · <b style="color:#20968b">{{r.issuer}}</b> · <b style="color:#668ab7">Equal-weighted sector</b> · zero line at centre</figcaption>
</figure>
<aside *ngFor="let c of r.conflicts">{{c}}</aside>
<p *ngFor="let g of r.missing">{{g}}</p>
<div class="grid">
<details *ngFor="let d of r.readiness|keyvalue">
<summary>{{labels[d.key]}} · {{d.value}}</summary>
<ng-container *ngIf="r.panels[d.key] as panel"><ng-container *ngTemplateOutlet="values;context:{$implicit:panel}"></ng-container></ng-container>
</details></div>
<details><summary>Issuer, annual filings and event history</summary><ng-container *ngTemplateOutlet="values;context:{$implicit:r.context}"></ng-container></details>
<details><summary>Exposure relationships</summary>
<p *ngFor="let x of r.exposures">{{x.entity}} · {{x.type}} · {{x.target}} · {{x.degree}} · {{x.uncertainty}}<br>
<small>Effective {{x.effective}} through {{r.cutoff}} · {{x.citations.join(' · ')}}</small></p></details>
<h4>Cross-domain observations</h4>
<article *ngFor="let f of r.findings"><b>{{f.text}}</b>
<ng-container *ngTemplateOutlet="values;context:{$implicit:f.calculations}"></ng-container>
<small>Available {{f.available}} · {{f.citations.join(' · ')}}</small>
<p>Alternatives · {{f.alternatives.join(', ')}}</p><small>{{f.missing[0]}}</small></article>
<details><summary>Research hypotheses · {{r.hypotheses.length}} unvalidated</summary>
<p *ngFor="let h of r.hypotheses"><b>{{h.question}}</b> {{h.scope}} · {{h.status}} · {{h.validation}} {{h.falsification}}<br>
<small>{{h.citations.join(' · ')}}</small></p></details>
<details><summary>Supporting citations and vintages</summary>
<details *ngFor="let c of r.catalog|keyvalue"><summary>{{c.key}} · {{c.value.source}} · {{c.value.available}}</summary>
<small>{{c.value.fingerprint}}</small><pre>{{c.value.rows|json}}</pre></details></details>
<p>{{r.limitations.join(' ')}}</p><small>External report SHA-256 · {{r.fingerprint}}</small>
</ng-container>
<ng-template #values let-data><dl><ng-container *ngFor="let row of display(data)"><dt>{{row.name}}</dt><dd>{{row.value}}</dd></ng-container></dl></ng-template>
</section>`})
export class ExternalLabComponent {
 @Input() saved?:ExternalReport;
 @Input() agent=false;
 @Output() selection=new EventEmitter<string|undefined>();
 private http=inject(HttpClient);
 private url='http://'+location.hostname+':8000/api/research-agent/fictional-external/';
 labels:Record<string,string>={sector:'Sector and industry',macro:'Macroeconomics',institutional:'Institutional ownership and flows',global:'International markets',commodity:'Commodities',currency:'Currencies'};
 enabled=false;cases:Scenario[]=[];issuer='Rise';scene='Divergence';width='5';cut='full';
 preview?:ExternalReport;message='';
 get issuers(){return [...new Set(this.cases.map(c=>c.issuer))]}
 get filtered(){return this.cases.filter(c=>c.issuer===this.issuer)}
 get key(){return ['EXT',this.scene,this.width,this.cut].join('_')}
 reset(){this.preview=undefined;this.message='';this.selection.emit(this.enabled && this.cases.length?this.key:undefined)}
 issuerChanged(){this.scene=this.filtered[0].scene;this.reset()}
 toggle(){
   this.reset();
   if(this.enabled && !this.cases.length)this.http.get<{cases:Scenario[]}>(this.url+'EXT_CATALOG').subscribe({
      next:r=>{this.cases=r.cases;this.reset()},error:()=>this.message='External catalog unavailable.'});
 }
 inspect(){
   this.reset();const key=this.key;this.message='Checking evidence…';
   this.http.get<ExternalReport>(this.url+key).subscribe({
     next:r=>{if(this.enabled && this.key===key){this.preview=r;this.message=''}},
     error:()=>{if(this.key===key)this.message='External evidence unavailable.'}});
 }
 height(s:Sector,v:string){return Math.abs(+v)*48/Math.max(.00001,...[...s.companyDailyPct,...s.dailyPct].map(x=>Math.abs(+x)))}
 private fields=new WeakMap<object,{name:string;value:string}[]>();
 display(data:object){
   const cached=this.fields.get(data);if(cached)return cached;
   const rows:{name:string;value:string}[]=[];
   const walk=(obj:object,prefix:string)=>Object.entries(obj).forEach(([k,v])=>{
     const name=prefix+k.replace(/([a-z])([A-Z])/g,'$1 $2').replace(/Pct/g,'%').replace(/PP/g,'pp').replace(/BP/g,'bp');
     if(v && typeof v==='object' && !Array.isArray(v))walk(v,name+' · ');
     else rows.push({name,value:Array.isArray(v)?v.map(x=>Array.isArray(x)?x.join(' / '):x).join(' · '):String(v??'Unavailable')});
   });
   walk(data,'');this.fields.set(data,rows);return rows;
 }
}

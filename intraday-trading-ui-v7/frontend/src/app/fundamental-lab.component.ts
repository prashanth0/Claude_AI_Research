import {Component,EventEmitter,Input,Output,inject} from '@angular/core';
import {CommonModule} from '@angular/common';
import {FormsModule} from '@angular/forms';
import {HttpClient} from '@angular/common/http';

export interface FinancialLab {
 selection:string; company:{issuer:string;basis:string;currency:string;scale:string};status:string;
 period:string;interval:string;cutoff:string;fingerprint:string;gaps:string[];auditor?:string;
 trend:{period:string;sales:string|null;profit:string|null;cashFlow:string|null}[];
 statements:Record<string,{section:string;value:string;unit:string;citation:string}>;
 metrics:Record<string,{group:string;value:string;unit:string;formula:string;citations:string[];available:string}>;
 checks:{check:string;state:string;difference:string|null;formula:string}[];
 findings:{observation:string;support:Record<string,string>;contradiction:string;alternative:string;missing:string;validation:string;citations:string[]}[];
 hypotheses:{relationship:string;question:string;validation:string;status:string;falsification:string}[];
 sources:Record<string,{id:string;available:string;source:string}>;
 bridge?:{priceReturn:number;excess:number;note:string;price:string;asOf:string};
 revisions:{period:string;changes:Record<string,string[]>}[];
}
@Component({selector:'fundamental-lab',standalone:true,imports:[CommonModule,FormsModule],
styles:[`
:host{display:block;margin:16px 0;min-width:0}
section{padding:18px;border:1px solid #8295ad66;border-radius:14px;overflow-wrap:anywhere}
nav{display:flex;gap:12px;align-items:end;flex-wrap:wrap}label{display:grid;gap:5px;font-size:12px}
select,button{padding:9px;border-radius:7px;border:1px solid #8093a8}
button{background:#116761;color:white;cursor:pointer}
summary{cursor:pointer;font-weight:600;padding:9px 0}
td,th{padding:7px;border-bottom:1px solid #8093a84d;text-align:left}table{width:100%;font-size:13px}
.scroll{overflow:auto} article{padding:6px 14px;border-left:3px solid #389d91;margin:12px 0}
small{opacity:.85}meter{width:75px;margin-right:8px}
`],
template:`
<section>
<small>FICTIONAL DEMO GROUP · SUPPLEMENTAL ISSUERS</small>
<h3>{{saved?'Saved fundamental research':'Fundamental research'}}</h3>
<nav *ngIf="!saved">
<label>Domain<select [(ngModel)]="enabled" (change)="reset()"><option [ngValue]="false">Choose domain</option><option [ngValue]="true">Fundamentals</option></select></label>
<ng-container *ngIf="enabled">
<label>Fictional company scenario<select [(ngModel)]="scene" (change)="reset()"><option *ngFor="let s of scenes">{{s}}</option></select></label>
<label>Reporting period<select [(ngModel)]="interval" (change)="reset()"><option value="annual">FY 2024</option><option value="quarter">Q4 2024</option></select></label>
<label>As of<select [(ngModel)]="horizon" (change)="reset()"><option value="full">14 March 2025</option><option value="early">10 February 2025</option></select></label>
<button type="button" (click)="inspect()">Inspect filings</button>
</ng-container></nav>
<p *ngIf="enabled">{{agent?'Run a fictional routing simulation to save this selection.':'Preview only. Save through Research Agent.'}}</p>
<p role="status">{{message}}</p>
<ng-container *ngIf="saved || preview as r">
<h4>{{r.company.issuer}} · {{r.interval}} · {{r.period}} · {{r.status}}</h4>
<small>{{r.company.basis}} · {{r.company.currency}} {{r.company.scale}} · {{r.cutoff}} · {{r.auditor}}</small>
<p *ngFor="let gap of r.gaps">{{gap}}</p>
<div class="scroll" *ngIf="r.trend.length"><table><tr><th>Period end</th><th>Revenue</th><th>Profit</th><th>Operating cash</th></tr>
<tr *ngFor="let row of r.trend"><td>{{row.period}}</td><td><meter *ngIf="row.sales as sales" [max]="r.interval==='annual'?1200:300" [value]="+sales"></meter>{{row.sales??"Unavailable"}}</td><td>{{row.profit??"Unavailable"}}</td><td>{{row.cashFlow??"Unavailable"}}</td></tr></table></div>
<article *ngFor="let f of r.findings"><b>{{f.observation}}</b>
<p><span *ngFor="let v of f.support|keyvalue">{{v.key}} {{v.value}} · </span>{{f.contradiction}}</p>
<p>Alternative · {{f.alternative}}. Missing · {{f.missing}}. {{f.validation}}</p><small>{{f.citations.join(' · ')}}</small></article>
<p *ngIf="r.bridge as bridge">Technical comparison · five-bar return {{bridge.priceReturn|percent:'1.2-3'}} · excess {{bridge.excess|percent:'1.2-3'}} · {{bridge.asOf}}. {{bridge.note}}</p>
<p *ngFor="let rev of r.revisions">Restatement · {{rev.period}} · {{rev.changes|json}}</p>
<details *ngIf="r.checks.length" [open]="r.status==='Review required'"><summary>Consistency checks</summary>
<p *ngFor="let c of r.checks">{{c.check}} · {{c.state}} {{c.difference}} · {{c.formula}}</p></details>
<details *ngFor="let section of sections"><summary>{{section}}</summary>
<ng-container *ngFor="let row of r.statements|keyvalue"><p *ngIf="row.value.section===section">{{row.key}} · {{row.value.value}} {{row.value.unit}} [{{row.value.citation}}]</p></ng-container></details>
<details *ngFor="let group of groups"><summary>{{group}}</summary>
<ng-container *ngFor="let m of r.metrics|keyvalue"><p *ngIf="m.value.group===group"><b>{{m.key}} · {{m.value.value}} {{m.value.unit}}</b><br>{{m.value.formula}}<br><small>{{m.value.available}} · {{m.value.citations.join(', ')}}</small></p></ng-container></details>
<p *ngFor="let h of r.hypotheses"><b>{{h.status}}</b> · {{h.relationship}} {{h.question}} {{h.validation}} Falsification · {{h.falsification}}</p>
<details><summary>Evidence and definitions</summary>
<p>p_ denotes the preceding period, b_ two periods earlier and y_ the prior year. Quarterly results are unannualized. avg uses opening and closing balances. pct means 100 times a ratio. Cash spending is a positive outflow.</p>
<p *ngFor="let s of r.sources|keyvalue">{{s.key}} · {{s.value.source}} · {{s.value.available}} · {{s.value.id}}</p></details>
<small>Report SHA-256 · {{r.fingerprint}}</small>
</ng-container></section>`})
export class FundamentalLabComponent {
 @Input() saved?:FinancialLab;
 @Input() agent=false;
 @Output() selection=new EventEmitter<string|undefined>();
 private http=inject(HttpClient);
 scenes='Growth Compression Divergence Debt Investment Working Exceptional Dilution Concentration Revision Conflict Loss Deficit Missing Mismatch Unpriced Bank NBFC Insurance AMC REIT Other Weakness Discrepancy'.split(' ');
 sections=['Income','Balance sheet','Cash flows','Notes','Quote'];
 groups=['Growth','Profitability','Cash flow','Strength','Efficiency','Working capital','Allocation','Valuation'];
 enabled=false;scene='Growth';interval='annual';horizon='full';message='';preview?:FinancialLab;
 get key(){return ['FUND',this.scene,this.interval,this.horizon].join('_')}
 reset(){this.message='';this.preview=undefined;this.selection.emit(this.enabled?this.key:undefined)}
 inspect(){
   this.reset();const key=this.key;this.message='Checking filings…';
   this.http.get<FinancialLab>('http://'+location.hostname+':8000/api/research-agent/fictional-fundamental/'+key).subscribe({
     next:data=>{if(this.enabled && key===this.key){this.preview=data;this.message=''}},
     error:()=>{if(key===this.key)this.message='Financial evidence unavailable.'}});
 }
}

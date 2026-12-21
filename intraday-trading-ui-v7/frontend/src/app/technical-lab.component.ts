import {Component,Input,Output,EventEmitter,inject} from '@angular/core';
import {CommonModule} from '@angular/common';
import {FormsModule} from '@angular/forms';
import {HttpClient} from '@angular/common/http';

interface Bar {time:string; close:number; high:number; low:number; open:number; volume:number}
export interface Lab {
  chart:Bar[]; regime:string; volatility:string; citation:string;
  metadata:{instrument:{issuer:string}; frame:string; cutoff:string; parameters:{n:number;fast:number;slow:number;signal:number}};
  findings:{observation:string; calculations:string[]; contradictions:string[]; alternative:string;validation:string}[];
  pivots:{kind:string;price:number;pivot:string;confirmed:string}[];
  hypotheses:{statement:string;status:string;validation:string;falsification:string}[];
  limitations:string[];
  metrics:Record<string,{value:number|null;unit:string;minimum:number;formula:string;issue:string}>
}

@Component({selector:'technical-lab',standalone:true,imports:[CommonModule,FormsModule],
styles:[`
:host{display:block;margin:16px 0;color:inherit}
section{padding:18px;border:1px solid #8295ad66;border-radius:14px;overflow-wrap:anywhere}
nav,header{display:flex;gap:12px;align-items:end;flex-wrap:wrap}
label{display:grid;gap:5px;font-size:12px}
select,button{padding:9px;border-radius:7px;border:1px solid #8093a8}
button{background:#116761;color:white;cursor:pointer}
svg{width:100%;max-height:230px;background:#102436;border-radius:10px;margin:12px 0}
small{opacity:.84} summary{cursor:pointer;font-weight:600;padding:10px 0}
td{padding:7px;border-bottom:1px solid #8093a84d;text-align:left}table{width:100%;font-size:13px}
`],
template:`
<section data-testid="technical-lab">
<small>FICTIONAL LAB · SEPARATE FROM FINANCIAL EVIDENCE</small>
<h3>{{saved?'Saved technical research':'Technical and price-volume research'}}</h3>
<nav *ngIf="!saved">
<label>Domain<select aria-label="Technical domain" [(ngModel)]="enabled" (change)="reset()">
<option [ngValue]="false">Choose domain</option><option [ngValue]="true">Technical and volume</option></select></label>
<ng-container *ngIf="enabled">
<label>Fictional series<select aria-label="Lab instrument" [(ngModel)]="symbol" (change)="reset()">
<option *ngFor="let name of symbols">{{name}}</option></select></label>
<label>Horizon<select aria-label="Lab horizon" [(ngModel)]="horizon" (change)="reset()"><option value="early">First 25 sessions</option><option value="full">All 49 sessions</option></select></label>
<label>Bar interval<select aria-label="Lab interval" [(ngModel)]="frame" (change)="reset()"><option *ngFor="let unit of frames">{{unit}}</option></select></label>
<button type="button" data-testid="technical-preview" (click)="run()">Inspect evidence</button>
</ng-container></nav>
<p *ngIf="enabled && !saved">{{agent?'Run a fictional routing simulation below to save this selection with the task.':'Preview only. Use Research Agent routing to persist a selection.'}}</p>
<p role="status">{{message}}</p>
<ng-container *ngIf="saved || preview as t">
<header><b>{{t.metadata.instrument.issuer}} · {{t.metadata.frame}}</b><span>{{t.regime}} · {{t.volatility}} volatility</span></header>
<small>Admitted synthetic bars through {{t.metadata.cutoff}} · lab calendar · raw INR</small>
<svg viewBox="0 0 800 200" role="img" aria-label="Closing price and share volume, latest completed bars">
<polyline fill="none" stroke="#6ce3cb" stroke-width="3" [attr.points]="line(t.chart)"/>
<rect *ngFor="let bar of t.chart;index as i" [attr.x]="i*800/t.chart.length+2" [attr.width]="800/t.chart.length-4" [attr.y]="194-height(t.chart,bar)" [attr.height]="height(t.chart,bar)" fill="#86afff"><title>{{bar.time}} · {{bar.volume}} shares</title></rect>
<circle *ngFor="let bar of t.chart;index as i" [attr.cx]="(i+.5)*800/t.chart.length" [attr.cy]="price(t.chart,bar)" r="5" fill="#6ce3cb" (mouseenter)="selected=bar"><title>{{bar.time}} · INR {{bar.close}}</title></circle>
</svg>
<p *ngIf="selected || t.chart[t.chart.length-1] as bar">{{bar.time}} · Close ₹{{bar.close}} · {{bar.volume}} shares</p>
<p *ngFor="let row of t.findings">{{row.observation}} <small>{{row.calculations.join(' · ')}}</small><br>
<b *ngIf="row.contradictions.length">{{row.contradictions.join(', ')}}</b> <small>Alternative · {{row.alternative}}. {{row.validation}}</small></p>
<details><summary>Calculations and relative strength</summary>
<p>Window {{t.metadata.parameters.n}} · MACD {{t.metadata.parameters.fast}} / {{t.metadata.parameters.slow}} / {{t.metadata.parameters.signal}}</p>
<table><tr *ngFor="let row of t.metrics|keyvalue"><td>{{row.key}}</td><td>{{row.value.value===null?row.value.issue:(row.value.value|number:'1.0-8')}} {{row.value.unit}}</td><td>{{row.value.formula}} · minimum {{row.value.minimum}} bars</td></tr></table></details>
<details><summary>Confirmed structure · {{t.pivots.length}} recent pivots</summary>
<p *ngFor="let p of t.pivots">{{p.kind}} {{p.price}} at {{p.pivot}} · confirmed {{p.confirmed}}</p></details>
<p *ngFor="let h of t.hypotheses"><b>{{h.status}}</b> · {{h.statement}} {{h.validation}} Falsification · {{h.falsification}}</p>
<p>{{t.limitations.join(' ')}}</p><small>Input bundle SHA-256 · {{t.citation}}</small>
</ng-container></section>`})
export class TechnicalLabComponent {
 @Input() saved?:Lab;
 @Input() agent=false;
 @Output() selection=new EventEmitter<string|undefined>();
 private http=inject(HttpClient);
 symbols=['Rise','Fall','Range','Reverse','Divergence','Expansion','Contraction','Gap','Breakout','Failed','Flat','Dry'];
 frames=['minute','hour','day','week'];
 symbol='Rise';frame='minute';horizon='full';enabled=false;message='';
 preview?:Lab;selected?:Bar;
 get key(){return ['TECH',this.symbol,this.frame,this.horizon].join('_')}
 reset(){this.preview=undefined;this.selected=undefined;this.message='';this.selection.emit(this.enabled?this.key:undefined)}
 run(){
   this.reset();const key=this.key;this.message='Checking completed bars…';
   this.http.get<Lab>('http://'+location.hostname+':8000/api/research-agent/fictional-technical/'+key).subscribe({
     next:r=>{if(key===this.key && this.enabled){this.preview=r;this.message=''}},
     error:()=>{if(key===this.key)this.message='Evidence unavailable.'}});
 }
 price(rows:Bar[],b:Bar){const prices=rows.map(r=>r.close),low=Math.min(...prices),span=Math.max(...prices)-low;return span?130-115*(b.close-low)/span:70}
 height(rows:Bar[],b:Bar){return 48*b.volume/Math.max(1,...rows.map(r=>r.volume))}
 line(rows:Bar[]){return rows.map((b,i)=>[(i+.5)*800/rows.length,this.price(rows,b)].join(',')).join(' ')}
}

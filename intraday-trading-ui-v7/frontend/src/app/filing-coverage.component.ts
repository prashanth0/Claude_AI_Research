import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import type { FilingCoverage } from './api.service';

@Component({
  selector:'app-filing-coverage', standalone:true, imports:[CommonModule],
  template:`
    <section *ngIf="rows.length" aria-label="Consolidated filing coverage" data-testid="filing-coverage">
      <div class="head"><b>Reliance Industries Limited · Consolidated annual reports</b>
        <span>{{count}} of {{rows.length}} years admitted</span></div>
      <div class="years">
        <div *ngFor="let row of rows"><b>{{row.period}}</b>
          <strong [class.ready]="row.status==='ADMITTED'">{{row.status.replaceAll('_',' ') | lowercase}}</strong>
          <small>{{row.candidate}}</small>
        </div>
      </div>
      <p *ngFor="let reason of reasons">{{reason}}</p>
      <p *ngIf="!count">No financial figures or trends can be reported. Listing identifiers describe required files only.</p>
    </section>`,
  styles:[`
    section{font-size:13px;line-height:1.5;color:#232d43;background:#fff;border:1px solid #dce2ef;border-radius:14px;padding:16px 18px;margin:14px 0}
    .head,.years,.years div{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
    .head b{font-size:15px}.head span,p,small{color:#56647c}
    .years{margin:12px 0}.years div{padding:10px 14px;background:#f5f7fc;border-radius:9px;flex:1;min-width:140px}
    small{width:100%;font-size:11px;letter-spacing:.03em}strong{color:#884609;font-weight:650}strong::first-letter{text-transform:uppercase}
    strong.ready{color:#12635f}p{margin:5px 0 0}
  `]
})
export class FilingCoverageComponent {
  @Input() rows:FilingCoverage[]=[];
  get count(){return this.rows.filter(r=>r.status==='ADMITTED').length}
  get reasons(){return [...new Set(this.rows.filter(r=>r.status!=='ADMITTED').map(r=>r.reason))]}
}

import { CommonModule } from '@angular/common';
import { Component, inject, OnDestroy, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Subscription } from 'rxjs';
import { FilingCoverageComponent } from './filing-coverage.component';
import { ApiService, EvidenceSource, FilingCoverage } from './api.service';

@Component({
  selector: 'app-evidence-readiness', standalone: true, imports: [CommonModule, FormsModule, FilingCoverageComponent],
  templateUrl: './evidence-readiness.component.html', styleUrl: './evidence-readiness.component.css'
})
export class EvidenceReadinessComponent implements OnInit, OnDestroy {
  private api = inject(ApiService);
  private sub?: Subscription;
  busy = false;
  error = '';
  filings:FilingCoverage[]=[];
  records: EvidenceSource[] = [];
  filtered: EvidenceSource[] = [];
  selected?: EvidenceSource;
  search = '';
  state = '';
  domain = '';
  group = '';
  page = 0;
  size = 8;
  categories: string[] = [];
  groups: string[] = [];
  statuses: string[] = [];
  domains: string[] = [];
  admitted = 0;
  synthetic = 0;
  conflicts = 0;
  ngOnInit() { this.reload(); }
  ngOnDestroy() { this.sub?.unsubscribe(); }

  reload() {
    this.sub?.unsubscribe();
    this.busy = true;
    this.error = '';
    this.sub = this.api.evidenceReadiness().subscribe({
      next: response => {
        this.filings = response.filing_coverage ?? [];
        this.records = response.sources;
        this.domains = response.domains;
        this.categories = [...new Set(this.records.map(r => r.domain))].sort();
        this.groups = [...new Set(this.records.map(r => r.source))].sort();
        this.statuses = [...new Set(this.records.map(r => r.status))].sort();
        this.admitted = this.records.filter(r => r.status === 'ADMITTED').length;
        this.synthetic = this.records.filter(r => r.status === 'SYNTHETIC_ONLY').length;
        this.conflicts = this.records.filter(r => r.status === 'CONFLICTING').length;
        this.busy = false;
        this.filter();
      },
      error: () => {
        this.busy = false;
        this.records = this.filtered = [];
        this.selected = undefined;
        this.error = 'The evidence register could not be verified. Check local files and reload.';
      }
    });
  }
  label(value: string) { return value.toLowerCase().replace(/_/g, ' '); }
  get visible() { return this.filtered.slice(this.page * this.size, (this.page + 1) * this.size); }
  get pages() { return Math.ceil(this.filtered.length / this.size); }
  filter() {
    const q = this.search.trim().toLowerCase();
    this.filtered = this.records.filter(r =>
      (!this.state || this.state === r.status) && (!this.group || this.group === r.source)
      && (!this.domain || this.domain === r.domain)
      && [r.instrument, r.evidence_id, r.artifact, r.source].join(' ').toLowerCase().includes(q));
    this.move(0);
  }
  move(page: number) { this.page = page; this.selected = this.visible[0]; }
  clear() { this.search = this.domain = this.group = this.state = ''; this.filter(); }
}

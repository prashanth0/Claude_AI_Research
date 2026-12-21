import { CommonModule } from '@angular/common';
import { Component, Input } from '@angular/core';
import type { FinancialAnalysis, FinancialObservation, FinancialCalculation } from './api.service';

type Cell = FinancialObservation | FinancialCalculation;
type Group = { key: string; label: string; unit: string; cells: Map<string, Cell> };

@Component({
  selector: 'app-financial-brief', standalone: true, imports: [CommonModule],
  templateUrl: './financial-brief.component.html', styleUrl: './financial-brief.component.css'
})
export class FinancialBriefComponent {
  analysis!: FinancialAnalysis;
  statements: Group[] = [];
  calculations: Group[] = [];
  selected?: Cell;
  sources: FinancialObservation[] = [];
  method = '';
  private index = new Map<string, FinancialObservation>();

  @Input({required:true}) set report(data: FinancialAnalysis) {
    this.analysis = data;
    this.statements = this.group(data.observations);
    this.calculations = this.group(data.calculations);
    this.index = new Map(data.observations.map(o => [o.citation, o]));
    this.select(data.calculations[0] ?? data.observations[0]);
  }

  private group(cells: Cell[]) {
    const groups = new Map<string,Group>();
    for (const cell of cells) {
      if (!groups.has(cell.metric)) {
        groups.set(cell.metric, {key:cell.metric, label:cell.label, cells:new Map(),
          unit:'normalized_unit' in cell ? cell.normalized_unit : cell.unit});
      }
      groups.get(cell.metric)!.cells.set(cell.period, cell);
    }
    return [...groups.values()];
  }

  select(cell: Cell) {
    this.selected = cell;
    this.method = 'method' in cell ? cell.method : 'Reported value in its original unit, normalized for comparison';
    this.sources = 'citations' in cell
      ? cell.citations.map(id => this.index.get(id)).filter((r): r is FinancialObservation => !!r) : [cell];
  }

  direction(cell: Cell) { return 'direction' in cell ? cell.direction : null; }
}

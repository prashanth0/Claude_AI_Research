import {CommonModule} from '@angular/common';
import {Component, OnInit, inject} from '@angular/core';
import {ApiService, McpReadiness} from './api.service';

@Component({
  selector:'app-mcp-readiness',
  standalone:true,
  imports:[CommonModule],
  templateUrl:'./mcp-readiness.component.html',
  styleUrl:'./mcp-readiness.component.css'
})
export class McpReadinessComponent implements OnInit {
  private api=inject(ApiService);
  loading=true;
  error='';
  readiness:McpReadiness|null=null;

  ngOnInit(){this.refresh()}

  refresh(){
    this.loading=true;
    this.error='';
    this.api.researchToolReadiness().subscribe({
      next:value=>{this.readiness=value;this.loading=false},
      error:()=>{this.error='Local research-tool readiness could not be loaded.';this.loading=false}
    });
  }
}

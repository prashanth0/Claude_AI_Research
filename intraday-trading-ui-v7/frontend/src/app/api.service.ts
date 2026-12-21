import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';

export interface EvidenceSource {
  evidence_id: string; source: string; provider: string; instrument: string; exchange: string;
  domain: string; start: string|null; end: string|null; published: string|null;
  available: string|null; acquired: string|null; artifact: string; location: string;
  schema_version: string; sha256: string; other_sha256: string|null; status: string; quality: string;
  availability: string; integrity: string; provenance: string; permission: string;
  permission_kind: string; permission_scope: string[]; restrictions: string[];
  verified_on: string; verification_method: string; reason: string; action: string;
  limitations: string[]; synthetic: boolean; retention_until?:string|null;
}
export interface FilingCoverage { period:string; candidate:string; status:string; reason:string }
export interface Readiness {
  filing_coverage?: FilingCoverage[];
  mode: 'OFFLINE_DETERMINISTIC'; domains: string[]; synthetic_domains: string[]; sources: EvidenceSource[];
}

export interface OfflineResearchDomainOption {
  value: string;
  label: string;
}

export interface OfflineResearchOptions {
  execution_mode: 'OFFLINE_LOCAL_ONLY';
  instruments: Array<{ symbol: string; market: string; exchange: string }>;
  domains: OfflineResearchDomainOption[];
}

export interface OfflineResearchRequest {
  include_synthetic?: boolean;
  instrument: string;
  market: 'NSE';
  research_objective: string;
  requested_domains: string[];
}

export interface OfflineResearchReference {
  source_identifier: string;
  source_collection: string;
  source_artifact: string;
  evidence_fingerprint: string | null;
  instrument: string;
  observation_period: string | null;
  verification_status: string;
  reference_role: string;
  known_limitations: string[];
}

export interface FinancialObservation {
  metric:string; label:string; period:string; reported:string; value:string;
  unit:string; currency:string; normalized_unit:string; definition:string;
  page:number; section:string; table_name?:string|null; profit_attribution?:string|null; citation:string; record:string; document:string; document_sha256:string;
  published:string; available:string; restatement:string; verification:string;
}
export interface FinancialCalculation {
  metric:string; label:string; period:string; value:string; unit:string;
  method:string; direction:string|null; citations:string[];
}
export interface FinancialAnalysis {
  classification:'ADMITTED'|'SYNTHETIC_ONLY'; company:string; issuer_id:string; basis:string;
  periods:string[]; observations:FinancialObservation[]; calculations:FinancialCalculation[];
  missing:string[]; questions:string[]; limitations:string[];
}

export interface ResearchHistory { status:string; synthetic:boolean; more:boolean; tasks:Array<{task_id:string; instrument:string; domain:string; created_at:string; evidence_status:string; periods:number[]}>; }
export interface OfflineResearchResponse {
  task_id: string;
  status: string;
  created_at: string;
  completed_at: string;
  execution_mode: 'OFFLINE_LOCAL_ONLY';
  instrument: string;
  market: string;
  exchange: string;
  research_objective: string;
  requested_domains: string[];
  evidence_availability: Record<string, number>;
  data_provenance: OfflineResearchReference[];
  research_findings: Array<{ classification: string; statement: string; citation_ids: string[]; record?: string }>;
  draft_hypotheses: Array<{ statement: string; status: string; supporting_citation_ids: string[]; limitations: string[] }>;
  missing_information: string[];
  contradictory_evidence: OfflineResearchReference[];
  limitations: string[];
  brief: {
    filing_coverage: FilingCoverage[];
    financial_status: 'UNAVAILABLE'|'PARTIAL'|'AVAILABLE'|null;
    include_synthetic: boolean;
    financials: FinancialAnalysis|null;
    synthetic_financials: FinancialAnalysis|null;
    synthetic_examples: Array<{statement:string; citation_id:string; record:string}>;
    admission_decisions: EvidenceSource[];
    domains: Array<{ domain: string; label: string; requested: boolean; status: string; finding_count: number; evidence_reference_ids: string[]; explanation: string }>;
    evidence_inventory: OfflineResearchReference[];
    observed_facts: Array<{ classification: string; statement: string; citation_ids: string[] }>;
    previously_validated_findings: Array<{ classification: string; statement: string; citation_ids: string[] }>;
    inferences: Array<{ classification: string; statement: string; citation_ids: string[] }>;
  };
}

export interface McpReadiness {
  execution_mode: 'OFFLINE_LOCAL_ONLY';
  mcp_server: {status:string;transport:string;process_state:string;network_endpoint_exposed:boolean;sdk:string};
  tools: Array<{name:string;description:string;authorization:string;execution_limits:string}>;
  supported_domains: string[];
  actual_evidence: {status:string;eligible_source_count:number};
  synthetic_demonstration: {status:string;eligible_source_count:number;requires_explicit_launch_grant_and_tool_selection:boolean};
  restrictions: string[];
  recent_executions: Array<{at:string;tool:string;code:string;synthetic:boolean;duration_ms:number}>;
}

export type ResearchProviderId = 'deterministic_fixture'|'codex'|'copilot'|'openai'|'gemini'|'local';
export interface ResearchProvider {
  id: ResearchProviderId;
  name: string;
  ready: boolean;
  auth: string;
  mode: 'DETERMINISTIC_LOCAL'|'GENUINE_LLM';
  reason: string;
}
export interface ResearchAgentReadiness {
  providers: ResearchProvider[];
  demo_objective: string;
  subscription_limits: {sessions:number; max_tool_calls:number; max_duration_seconds:number;
    max_model_requests:number; max_total_tokens:number; max_output_tokens_per_call:number;
    max_additional_cost_usd:number; allow_paid_fallback:boolean};
  execution_mode: 'DETERMINISTIC_LOCAL_ONLY';
  external_model_execution: 'NOT_AUTHORIZED';
  credentials_checked: false;
  provider_config_checked: false;
  provider_execution_readiness?: {
    verdict:string;execution_authorized:boolean;shared_invariants:string[];
    provider_factories:Record<string,unknown>;limits:ResearchAgentReadiness['subscription_limits'];
    providers:Array<{provider:string;name:string;state:string;offline_local:Record<string,unknown>;
      gates:Array<{requirement:string;state:string;evidence:string;owner_action:string}>}>;
  };
  market_data_requests: 0;
  strategy_evaluation: false;
  supported_instruments: string[];
  supported_domains: string[];
  evidence_backed_tool_domains: string[];
  limits: {
    max_model_calls: number;
    max_tool_calls: number;
    max_iterations: number;
    max_duration_seconds: number;
    max_total_tokens: number;
    max_cost_usd: number;
    external_model_execution: false;
  };
}

export interface RoutingOptions {
  cross?:string;
  external?:string;
  event?:string;
  fundamental?:string;
  technical?:string;
  request_id:string;
  preference:'auto'|'codex'|'copilot';
  scenario:'steady'|'switch'|'round_trip'|'pause'|'rate'|'temporary';
  failover:boolean;
  auto_resume:boolean;
}
export interface ResearchAgentRequest {
  routing?:RoutingOptions;
  provider: ResearchProviderId;
  objective: string;
  instrument: string;
  market: 'NSE';
  exchange: 'NSE';
  requested_domains: string[];
  evidence_mode: 'ACTUAL_ONLY' | 'SYNTHETIC_DEMO';
  execution_mode: 'DETERMINISTIC_LOCAL'|'GENUINE_LLM';
  use_history: boolean;
}

export interface DomainAnalysis {
  cross_lab?:import('./cross-lab.component').CrossReport;
  external_lab?:import('./external-lab.component').ExternalReport;
  event_lab?:import('./event-lab.component').EventReport;
  fundamental_lab?:import('./fundamental-lab.component').FinancialLab;
  technical_lab?:import('./technical-lab.component').Lab;
  plan:Array<{domain:string; question:string; engine:string; dependencies:string[]}>;
  horizon:string; as_of:string; coverage:string; status:string;
  instrument:{issuer:string; market:string; currency:string; zone:string};
  rejected:Record<string,string>;
  domains:Array<{
    name:string; status:string; quality:string; observations:string[]; missing:string[];
    conflicts:string[]; limitations:string[];
    findings:Array<{text:string; citations:string[]}>;
    calculations:Array<{text:string; method:string; citations:string[]}>;
    hypotheses:Array<{statement:string; status:string; validation:string; citations:string[]}>;
  }>;
}
export interface ResearchAgentTask {
  checkpoint?: {
    analysis?:DomainAnalysis|null;
    options:RoutingOptions;
    owner:string|null; states:Record<string,string>; requests:Record<string,number>;
    pause_reason:string|null;
    remaining:{tools:number;seconds:number;sessions:number;transitions:number;requests:number};
    completed:string[]; pending:string[];
    verified_at:string|null; revision:number; authorized_until:number;
    transitions:Array<{previous:string|null;provider:string;reason:string;tools:number;requests:number}>;
  };
  task_id: string;
  status: string;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  objective: string;
  instrument: string;
  market: string;
  exchange: string;
  requested_domains: string[];
  evidence_mode: 'ACTUAL_ONLY' | 'SYNTHETIC_DEMO';
  execution_mode: 'DETERMINISTIC_LOCAL'|'GENUINE_LLM';
  model_provider: string;
  model_name: string;
  model_calls: number;
  external_model_calls: number;
  external_network_attempts: number;
  plan: {
    revision: number;
    revision_reason: string | null;
    required_periods: number[];
    tasks: Array<{id: string; title: string; objective: string; candidate_tools: string[]}>;
  } | null;
  plan_revisions: Array<NonNullable<ResearchAgentTask['plan']>>;
  tool_calls: Array<{name: string; status: string; explanation:string; summary: Record<string, unknown>}>;
  attempted_tools:number;
  discovered_tools:string[];
  interpretations:Array<{origin_provider?:string;text:string;citation_ids:string[]}>;
  input_tokens:number;
  output_tokens:number;
  findings: Array<{
    classification: string;
    statement: string;
    citation_ids: string[];
    evidence_ids: string[];
    verification_status: string;
    evidence_mode: string;
    research_domain: string;
    observation_period: string | null;
    fingerprint: string | null;
  }>;
  draft_hypotheses: Array<{statement: string; status: string; supporting_citation_ids: string[]; limitations: string[]}>;
  missing_information: string[];
  contradictory_evidence: string[];
  unsupported_claims: string[];
  domain_status: Record<string, string>;
  limitations: string[];
  verified_citation_ids: string[];
  reused_memory_task_ids: string[];
  stale_memory_task_ids: string[];
  user_message: string | null;
  error_code: string | null;
}

@Injectable({providedIn:'root'})
export class ApiService {
  private http=inject(HttpClient);
  private base=`http://${window.location.hostname || '127.0.0.1'}:8000/api`;
  health(){return this.http.get<any>(`${this.base}/system/diagnostics`)}
  deliveryHealth(){return this.http.get<any>(`${this.base}/delivery/health`)}
  deliverySnapshot(){return this.http.get<any>(`${this.base}/delivery/snapshot`)}
  deliveryRun(){return this.http.post<any>(`${this.base}/delivery/run`,{})}
  deliveryRunStatus(){return this.http.get<any>(`${this.base}/delivery/run`)}
  deliveryMaturity(){return this.http.get<any>(`${this.base}/delivery/maturity`)}
  deliveryMarketData(){return this.http.get<any>(`${this.base}/delivery/market-data`)}
  snapshot(){return this.http.get<any>(`${this.base}/research/snapshot`)}
  runNow(){return this.http.post<any>(`${this.base}/agent/run`,{})}
  auto(){return this.http.get<any>(`${this.base}/auto`)}
  setAuto(enabled:boolean){return this.http.post<any>(`${this.base}/auto`,{enabled})}
  aiStatus(){return this.http.get<any>(`${this.base}/ai/status`)}
  aiProviderSmokeTest(){return this.http.post<any>(`${this.base}/ai/provider/smoke-test`,{})}
  aiExperience(query="",limit=30){return this.http.get<any>(`${this.base}/ai/experience?query=${encodeURIComponent(query)}&limit=${limit}`)}
  addAiExperience(context:string,lesson:string,outcome:string,tags:string[]=[]){return this.http.post<any>(`${this.base}/ai/experience`,{context,lesson,outcome,tags})}
  aiLearning(){return this.http.get<any>(`${this.base}/ai/learning`)}
  createAiLearningExperiment(candidate_name:string,cases:any[]){return this.http.post<any>(`${this.base}/ai/learning/experiments`,{candidate_name,cases})}
  promoteAiLearningExperiment(experimentId:string){return this.http.post<any>(`${this.base}/ai/learning/experiments/${encodeURIComponent(experimentId)}/promote`,{approved:true,confirmation:`PROMOTE ${experimentId}`})}
  chat(message:string,history:any[],mode='research-aware'){return this.http.post<any>(`${this.base}/ai/chat`,{message,history,mode})}
  agenticResearch(message:string,history:any[],parentTaskId?:string,contextScope='intraday'){return this.http.post<any>(`${this.base}/ai/agent`,{message,history,parent_task_id:parentTaskId||null,context_scope:contextScope})}
  aiTasks(limit=50){return this.http.get<any>(`${this.base}/ai/tasks?limit=${limit}`)}
  aiTask(taskId:string){return this.http.get<any>(`${this.base}/ai/tasks/${encodeURIComponent(taskId)}`)}
  aiGovernance(){return this.http.get<any>(`${this.base}/ai/governance`)}
  aiChanges(){return this.http.get<any>(`${this.base}/ai/changes`)}
  aiChange(proposalId:string){return this.http.get<any>(`${this.base}/ai/changes/${encodeURIComponent(proposalId)}`)}
  proposeAiChange(path:string,rationale:string,proposedContent:string){return this.http.post<any>(`${this.base}/ai/changes/propose`,{path,rationale,proposed_content:proposedContent})}
  approveAiChange(proposalId:string){return this.http.post<any>(`${this.base}/ai/changes/${encodeURIComponent(proposalId)}/approve`,{approved:true,confirmation:`APPLY ${proposalId}`})}
  verifyAiChange(proposalId:string,suite:'focused'|'syntax'='focused'){return this.http.post<any>(`${this.base}/ai/changes/${encodeURIComponent(proposalId)}/verify`,{suite})}
  diagnoseAiChange(proposalId:string){return this.http.post<any>(`${this.base}/ai/changes/${encodeURIComponent(proposalId)}/diagnose`,{})}
  rollbackAiChange(proposalId:string){return this.http.post<any>(`${this.base}/ai/changes/${encodeURIComponent(proposalId)}/rollback`,{approved:true,confirmation:`ROLLBACK ${proposalId}`})}
  parallel(){return this.http.get<any>(`${this.base}/parallel`)}
  baselineResolutionPreview(){return this.http.get<any>(`${this.base}/parallel/resolution-preview`)}
  baseline(id:string){return this.http.get<any>(`${this.base}/parallel/${encodeURIComponent(id)}`)}
  deleteBaseline(id:string){return this.http.delete<any>(`${this.base}/parallel/${encodeURIComponent(id)}`)}
  reviewBaseline(id:string){return this.http.post<any>(`${this.base}/parallel/review/${encodeURIComponent(id)}`,{})}
  generateCandidates(focus='find_better_combinations'){return this.http.post<any>(`${this.base}/parallel/generate`,{focus})}
  previewCandidateFreeze(candidate:any){return this.http.post<any>(`${this.base}/parallel/freeze/preview`,{candidate})}
  freezeCandidate(candidate:any,parent='V3.5'){return this.http.post<any>(`${this.base}/parallel/freeze`,{candidate,parent_id:parent})}
  dayDetail(day:string){return this.http.get<any>(`${this.base}/day/${encodeURIComponent(day)}`)}
  dayBaselines(day:string){return this.http.get<any>(`${this.base}/day/${encodeURIComponent(day)}/baselines`)}
  stockDetail(day:string,ticker:string){return this.http.get<any>(`${this.base}/day/${encodeURIComponent(day)}/stock/${encodeURIComponent(ticker)}`)}
  evaluationDay(day:string){return this.http.get<any>(`${this.base}/evaluation/day/${encodeURIComponent(day)}`)}
  runEvaluation(day:string){return this.http.post<any>(`${this.base}/evaluation/run-day`,{day})}
  runEvaluationAll(){return this.http.post<any>(`${this.base}/evaluation/run-all`,{})}
  evaluationStatus(){return this.http.get<any>(`${this.base}/evaluation/status`)}
  parameterizedEvaluation(day?:string){return this.http.get<any>(`${this.base}/evaluation/parameterized`+(day?`?day=${encodeURIComponent(day)}`:''))}
  researchCycle(auto_freeze=false){return this.http.post<any>(`${this.base}/research/cycle`,{auto_freeze})}
  projectKnowledgeStatus(){return this.http.get<any>(`${this.base.replace('/api','')}/api/project/knowledge/status`)}
  indexProjectKnowledge(){return this.http.post<any>(`${this.base.replace('/api','')}/api/project/knowledge/index`,{})}
  searchProjectKnowledge(q:string,limit=10){return this.http.get<any>(`${this.base.replace('/api','')}/api/project/knowledge/search?q=${encodeURIComponent(q)}&limit=${limit}`)}
  webResearch(question:string){return this.http.post<any>(`${this.base}/ai/web-research`,{question})}
  orchestrationPlan(message:string,contextScope='intraday'){return this.http.post<any>(`${this.base}/ai/orchestration/plan`,{message,context_scope:contextScope})}
  aiContext(question:string){return this.http.get<any>(`${this.base}/ai/context?question=${encodeURIComponent(question)}`)}
  evidenceReadiness(){return this.http.get<Readiness>(this.base+"/research-brief/readiness?include_financial=true")}
  offlineResearchOptions(){return this.http.get<OfflineResearchOptions>(`${this.base}/research-brief/options`)}
  submitOfflineResearchBrief(request:OfflineResearchRequest){return this.http.post<OfflineResearchResponse>(`${this.base}/research-brief`,request)}
  researchHistory(instrument:string,domain:string,synthetic:boolean,objective:string){return this.http.get<ResearchHistory>(`${this.base}/research-brief/history`,{params:{instrument,domain,synthetic,limit:20,...(objective?{objective}:{})}})}
  offlineResearchTask(taskId:string){return this.http.get<OfflineResearchResponse>(`${this.base}/research-brief/tasks/${encodeURIComponent(taskId)}`)}
  researchToolReadiness(){return this.http.get<McpReadiness>(`${this.base}/research-tools/readiness`)}
  researchCodexStatus(){return this.http.post<{status:string}>(this.base+"/research-agent/providers/codex/status",{})}
  researchAgentReadiness(){return this.http.get<ResearchAgentReadiness>(`${this.base}/research-agent/readiness`)}
  researchAgentTasks(limit=30){return this.http.get<ResearchAgentTask[]>(`${this.base}/research-agent/tasks?limit=${limit}`)}
  createResearchAgentTask(request:ResearchAgentRequest){return this.http.post<ResearchAgentTask>(`${this.base}/research-agent/tasks`,request)}
  researchAgentTask(taskId:string){return this.http.get<ResearchAgentTask>(`${this.base}/research-agent/tasks/${encodeURIComponent(taskId)}`)}
  recoverSimulation(taskId:string,provider:string,revision:number,renew:boolean){
    return this.http.post<ResearchAgentTask>(this.base+'/research-agent/tasks/'+taskId+'/recover',{provider,revision,renew});
  }
  cancelResearchAgentTask(taskId:string){return this.http.post<ResearchAgentTask>(`${this.base}/research-agent/tasks/${encodeURIComponent(taskId)}/cancel`,{})}
  createDayResearch(day:string){return this.http.post<any>(`${this.base}/proposals`,{
    parent_experiment_id:'V3.5', title:`Investigate ${day} prospective result`,
    rationale:`Use the completed ${day} prospective observation to identify what may explain the day's behaviour. This is a research question, not a conclusion.`,
    hypothesis:`Determine whether a repeatable condition associated with the ${day} observation improves or weakens the V3.5 hypothesis.`,
    change_type:'DAY_RESULT_INVESTIGATION',
    proposed_changes:[`Review ${day} stock-level behaviour`,`Check market, breadth, volume, volatility and timing context`,`Test any discovered condition separately on unseen data`],
    required_validation:['Historical split','Unseen split','Costs/slippage','Regime robustness','Prospective validation'],
    guardrails:["Do not alter V3.5","Do not use the target day outcome to tune the same test","Create a new experiment ID for any follow-up"]
  })}
}

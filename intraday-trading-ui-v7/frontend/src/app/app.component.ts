import { ResearchWorkspaceComponent } from './research-workspace.component';
import { CrossLabComponent } from './cross-lab.component';
import { ExternalLabComponent } from './external-lab.component';
import { EventLabComponent } from './event-lab.component';
import { FundamentalLabComponent } from './fundamental-lab.component';
import { TechnicalLabComponent } from './technical-lab.component';
import { FilingCoverageComponent } from './filing-coverage.component';
import { FinancialBriefComponent } from './financial-brief.component';
import { EvidenceReadinessComponent } from './evidence-readiness.component';
import {McpReadinessComponent} from './mcp-readiness.component';
import 'zone.js';
import {Component,OnDestroy,OnInit,inject} from '@angular/core';
import {CommonModule} from '@angular/common';
import {FormsModule} from '@angular/forms';
import {Subscription, timeout} from 'rxjs';
import {ApiService,OfflineResearchOptions,OfflineResearchResponse,ResearchAgentReadiness,ResearchAgentTask,ResearchProviderId} from './api.service';
import {BaselineDetailBinding} from './baseline-detail-binding.mjs';
import {FreezePreviewBinding} from './freeze-preview-binding.mjs';
import {hasRenderableStoredRule} from './baseline-rule-display.mjs';

@Component({selector:'app-root',standalone:true,imports:[ResearchWorkspaceComponent,CommonModule,FormsModule,CrossLabComponent,ExternalLabComponent,EventLabComponent,FundamentalLabComponent,TechnicalLabComponent,EvidenceReadinessComponent,FinancialBriefComponent,FilingCoverageComponent,McpReadinessComponent],templateUrl:'./app.component.html',styleUrl:'./app.component.css'})
export class AppComponent implements OnInit,OnDestroy{
  private api=inject(ApiService); private sub?:Subscription; private deliverySub?:Subscription; private offlineBriefSub?:Subscription; private researchAgentSub?:Subscription; private intradayPollHandle:any=null; private deliveryPollHandle:any=null; private researchAgentPollHandle:any=null; private destroyed=false;
  private snapshotRequestPending=false;
  resolutionPreview:any=null; resolutionPreviewLoading=false; resolutionPreviewError='';
  private baselineDetailBinding=new BaselineDetailBinding();
  private freezePreviewBinding=new FreezePreviewBinding();
  lab:'intraday'|'delivery'='intraday'; tab='home'; startupLoading=true; startupError=''; apiWaiting=false; snapshot:any; delivery:any; deliveryHealth:any; deliveryRunning=false; parallel:any; selectedDay=''; day:any; dayReport:any; selectedStock:any=null; selectedBaseline:any; baselineReview:any=null; baselineModalOpen=false; selectedCandidate:any=null; candidateModalOpen=false; freezePreviewCandidate:any=null; freezeSubmitting=false; candidates:any[]=[]; running=false; evaluating=false; researchRunning=false; auto=false; ai:any={configured:false}; evaluator:any={configured:false,auto_evaluate:true}; message=''; chatInput=''; chatBusy=false; chatMessages:any[]=[]; chatMode:'research-aware'|'agentic'='research-aware'; agentTask:any=null; agentSteps:any[]=[]; agentTasks:any[]=[]; governance:any=null; selectedTask:any=null; taskHistoryLoading=false; taskHistoryError=''; expandedCandidate:any=null; cycle:any=null; autoFreeze=false;
  offlineDemo=false;
  researchAgentReadiness:ResearchAgentReadiness|null=null;
  researchAgentLoading=false;
  researchAgentSubmitting=false;
  researchAgentError='';
  researchAgentTasks:ResearchAgentTask[]=[];
  researchAgentTask:ResearchAgentTask|null=null;
  researchAgentInstrument='RELIANCE-EQ';
  researchAgentObjective='Review Reliance annual research evidence';
  researchAgentDomains:string[]=['fundamental_analysis'];
  researchAgentEvidenceMode:'ACTUAL_ONLY'|'SYNTHETIC_DEMO'='ACTUAL_ONLY';
  researchAgentUseHistory=false;
  providerId:ResearchProviderId='deterministic_fixture';
  checkingAuth=false;
  routing=false;
  routeOptions:import('./api.service').RoutingOptions={
    request_id:'',preference:'auto',scenario:'steady',failover:true,auto_resume:false
  };
  get subscriptionProviders(){
    return this.researchAgentReadiness?.providers.filter(p=>['codex','copilot'].includes(p.id))||[];
  }
  get expiredSimulation(){return Date.now()/1000 >= (this.researchAgentTask?.checkpoint?.authorized_until||0)}
  configureRouting(enabled:boolean){
    this.routing=enabled;
    if(enabled)this.loadFictionalResearch();
  }
  recoverSimulation(provider:string,renew:boolean){
    const task=this.researchAgentTask;
    if(!task?.checkpoint||task.status!=='PAUSED'||this.researchAgentSubmitting)return;
    this.researchAgentSubmitting=true;
    this.researchAgentError='';
    this.researchAgentSub=this.api.recoverSimulation(task.task_id,provider,task.checkpoint.revision,renew).subscribe({
      next:t=>{this.researchAgentSubmitting=false;this.researchAgentTask=t;this.pollResearchAgentTask(t.task_id)},
      error:()=>{this.researchAgentSubmitting=false;this.researchAgentError='Cannot resume this simulation. Reopen it to review evidence, eligibility and remaining limits.'}
    });
  }
  get selectedResearchProvider(){return this.researchAgentReadiness?.providers.find(p=>p.id===this.providerId)}
  get researchAgentRunning(){return !!this.researchAgentTask && ['PENDING','PLANNING','RUNNING'].includes(this.researchAgentTask.status)}
  loadFictionalResearch(){
    if(!this.researchAgentReadiness)return;
    this.researchAgentInstrument='RELIANCE-EQ'; // Existing server's internal fixture routing key.
    this.researchAgentEvidenceMode='SYNTHETIC_DEMO';
    this.researchAgentObjective=this.researchAgentReadiness.demo_objective;
    this.researchAgentDomains=['fundamental_analysis'];
    this.researchAgentUseHistory=false;
  }
  chooseResearchProvider(id:ResearchProviderId){
    this.providerId=id;
    this.researchAgentError='';
    if(id!=='deterministic_fixture'){this.routing=false;this.loadFictionalResearch()}
  }
  checkCodexSignIn(){
    const provider=this.selectedResearchProvider;
    if(!provider||provider.id!=='codex'||this.checkingAuth)return;
    this.checkingAuth=true;
    this.api.researchCodexStatus().subscribe({
      next:r=>{provider.auth=r.status;this.checkingAuth=false},
      error:()=>{provider.auth='Sign-in status unavailable';this.checkingAuth=false}
    });
  }
  changeEvidence(mode:'ACTUAL_ONLY'|'SYNTHETIC_DEMO'){
    this.researchAgentEvidenceMode=mode;
    if(mode==='SYNTHETIC_DEMO')this.loadFictionalResearch();
    else if(this.researchAgentObjective===this.researchAgentReadiness?.demo_objective)this.researchAgentObjective='';
  }
  savedBriefId='';
  savedBriefMessage='';
  loadFinancialObjective(){
    if(this.offlineBriefSubmitting)return;
    this.offlineBriefInstrument='RELIANCE-EQ';
    this.offlineBriefDomains=['fundamental_analysis'];
    this.offlineBriefObjective="How have Reliance Industries' revenue, profitability, financial leverage and cash flow evolved across FY 2022–23, FY 2023–24 and FY 2024–25?";
    this.offlineDemo=false;
    this.offlineBriefTask=null;
    this.offlineBriefError=this.savedBriefMessage='';
  }
  reopenOfflineBrief(){
    const id=this.savedBriefId.trim();
    if(this.offlineBriefSubmitting || !id)return;
    this.offlineBriefTask=null;
    this.offlineBriefError=this.savedBriefMessage='';
    this.offlineBriefSubmitting=true;
    this.offlineBriefSub=this.api.offlineResearchTask(id).subscribe({
      next:task=>{
        this.offlineBriefInstrument=task.instrument;
        this.offlineBriefDomains=[...task.requested_domains];
        this.offlineBriefObjective=task.research_objective;
        this.offlineDemo=task.brief.include_synthetic;
        this.offlineBriefTask=task;
        this.savedBriefMessage='Reopened after checking the saved request and evidence.';
        this.offlineBriefSubmitting=false;
      },
      error:e=>{
        this.offlineBriefSubmitting=false;
        this.offlineBriefError=e.status===409?'Evidence changed or expired. Open Evidence Readiness before generating a new brief.':
          this.apiError(e,'The saved research task could not be reopened.');
      }
    });
  }
  private focusedOffline=false;
  offlineBriefOptions:OfflineResearchOptions|null=null; offlineBriefLoading=false; offlineBriefSubmitting=false; offlineBriefError=''; offlineBriefTask:OfflineResearchResponse|null=null; offlineBriefInstrument='RELIANCE-EQ'; offlineBriefObjective=''; offlineBriefDomains:string[]=['technical_analysis','fundamental_analysis','previous_research_findings'];
  nav=[['home','🏠','Home'],['days','📅','Trading Days'],['baselines','🎯','Baselines'],['research','🧠','AI Research'],['research-agent','🧭','Research Agent'],['evidence-readiness','\u25a4','Evidence Readiness'],['offline-brief','📄','Research Brief'],['research-tools','🔌','Research Tools'],['chat','💬','AI Chat'],['help','❔','How it works']];
  ngOnInit(){
    const initial=window.location.hash.slice(1);
    if(initial==='evidence-readiness'||initial==='offline-brief'||initial==='research-tools'||initial==='research-agent'){
      this.focusedOffline=true;
      this.startupLoading=false;
      this.go(initial);
      return;
    }
    this.openWorkspace();
  }
  private openWorkspace(){this.restoreChatState();this.refreshAgentWorkspace();this.refreshAll();this.refreshDelivery();this.pollDeliveryStatus();}
  ngOnDestroy(){this.destroyed=true;this.sub?.unsubscribe();this.deliverySub?.unsubscribe();this.offlineBriefSub?.unsubscribe();this.researchAgentSub?.unsubscribe();clearTimeout(this.intradayPollHandle);clearTimeout(this.deliveryPollHandle);clearTimeout(this.researchAgentPollHandle)}
  pollIntradayStatus(){if(this.destroyed||this.snapshotRequestPending)return;clearTimeout(this.intradayPollHandle);this.intradayPollHandle=null;this.snapshotRequestPending=true;this.sub=this.api.snapshot().subscribe({next:s=>{this.snapshotRequestPending=false;this.startupLoading=false;this.startupError='';this.snapshot=s;this.running=s.run?.status==='RUNNING';if(this.running)this.intradayPollHandle=setTimeout(()=>this.pollIntradayStatus(),3000)},error:(e:any)=>{this.snapshotRequestPending=false;const detail=this.apiError(e,'Intraday status API did not respond.');this.startupError=detail;if(!this.startupLoading)this.message=detail;this.intradayPollHandle=setTimeout(()=>this.pollIntradayStatus(),5000)}})}
  pollDeliveryStatus(){if(this.destroyed)return;this.deliverySub=this.api.deliveryRunStatus().subscribe({next:r=>{this.deliveryRunning=r?.status==='RUNNING';this.delivery={...(this.delivery||{}),run:r};if(r?.reports)this.delivery={...this.delivery,...r.reports};if(this.deliveryRunning)this.deliveryPollHandle=setTimeout(()=>this.pollDeliveryStatus(),3000)},error:(e:any)=>{this.message=this.apiError(e,'Delivery/Swing status API did not respond.')}})}
  get title(){return this.nav.find(n=>n[0]===this.tab)?.[2]||'Intraday Research'}
  get days(){return this.snapshot?.prospective_days||[]}
  hasRenderableStoredRule(baseline:any){return hasRenderableStoredRule(baseline)}
  get deliveryMatureCount(){return (this.delivery?.maturity||[]).filter((x:any)=>x.status==='MATURE').length}
  get baselines(){return [{baseline_id:'V3.5',name:'V3.5 — Official Frozen Baseline',official_baseline:true,frozen:true,hypothesis:this.snapshot?.frozen_hypothesis,days_observed:this.snapshot?.oos_days||0},...(this.snapshot?.parallel_baselines||[])]}
  get statusText(){if(this.focusedOffline)return 'Offline research tools · no market requests';if(this.running)return 'Daily research is running';if(!this.snapshot)return 'Connecting…';if(this.snapshot.oos_days===0)return 'Ready — waiting for completed trading data';return `${this.snapshot.oos_days} completed trading day${this.snapshot.oos_days===1?'':'s'} observed`}
  get statusTone(){return this.running?'running':this.snapshot?.oos_days>=15?'good':'observe'}
  get deliverySteps(){
    const names=['V1.36 Run','V1.36 Validate','V1.35 Run','V1.35 Validate'];
    const raw=this.delivery?.run?.steps||[];
    return names.map((name,i)=>{ const r=raw[i]||{}; return {...r,name,index:i+1,status:r.status||'PENDING',active:r.status==='RUNNING'||r.status==='RETRYING',done:r.status==='PASS',failed:r.status==='FAIL'}; });
  }
  get deliveryProgress(){ const steps=this.deliverySteps; const done=steps.filter((s:any)=>s.done).length; const active=steps.findIndex((s:any)=>s.active); return Math.round(((done+(active>=0?0.5:0))/4)*100); }
  get deliveryCurrentStep(){ return this.deliverySteps.find((s:any)=>s.active)?.name || (this.delivery?.run?.status==='SUCCEEDED'?'Complete':this.delivery?.run?.status==='FAILED'?'Failed':'Preparing'); }
  get freezePreview(){return this.freezePreviewBinding.reportFor(this.selectedCandidate)}
  get freezePreviewLoading(){return this.freezePreviewBinding.pendingFor(this.selectedCandidate)}
  get freezePreviewFailed(){return this.freezePreviewBinding.failedFor(this.selectedCandidate)}
  get canConfirmFreezeCandidate(){return this.freezePreviewCandidate===this.selectedCandidate&&this.freezePreviewBinding.canConfirm(this.selectedCandidate,this.candidateModalOpen,this.freezeSubmitting)}
  refreshDelivery(){this.api.deliverySnapshot().subscribe({next:d=>{this.delivery=d;this.deliveryRunning=d.run?.status==='RUNNING'},error:()=>{}});this.api.deliveryHealth().subscribe({next:h=>this.deliveryHealth=h,error:()=>{}})}
  switchLab(l:'intraday'|'delivery'){this.lab=l;this.tab='home';if(l==='delivery')this.refreshDelivery()}
  runDelivery(){if(this.deliveryRunning||this.apiWaiting)return;this.apiWaiting=true;this.deliveryRunning=true;this.api.deliveryRun().pipe(timeout({first:20000})).subscribe({next:()=>{this.apiWaiting=false;this.message='Delivery/Swing daily run started. V1.36 → validate → V1.35 → validate.';this.pollDeliveryStatus()},error:(e:any)=>{this.deliveryRunning=false;this.apiWaiting=false;this.message=this.apiError(e,'Could not start Delivery/Swing run.')}})}
  refreshAll(){this.pollIntradayStatus();this.api.parallel().subscribe({next:p=>this.parallel=p,error:e=>this.message=this.apiError(e,'Could not load baselines.')});this.api.aiStatus().subscribe({next:a=>this.ai=a});this.api.auto().subscribe({next:a=>this.auto=a.enabled});this.api.evaluationStatus().subscribe({next:e=>this.evaluator=e});}
  go(t:string){
    if(this.focusedOffline && t!=='offline-brief' && t!=='evidence-readiness' && t!=='research-tools' && t!=='research-agent'){
      this.focusedOffline=false; this.openWorkspace();
    }
    this.tab=t;if(t==='baselines'){this.api.parallel().subscribe(p=>this.parallel=p);this.loadBaselineResolutionPreview()}if(t==='research')this.refreshCandidates();if(t==='offline-brief')this.loadOfflineBriefOptions();if(t==='research-agent')this.loadResearchAgentWorkspace();if(t==='chat')this.api.aiStatus().subscribe(a=>this.ai=a)}
  loadOfflineBriefOptions(){if(this.offlineBriefOptions||this.offlineBriefLoading)return;this.offlineBriefLoading=true;this.offlineBriefError='';this.offlineBriefSub=this.api.offlineResearchOptions().subscribe({next:r=>{this.offlineBriefOptions=r;this.offlineBriefLoading=false},error:(e:any)=>{this.offlineBriefLoading=false;this.offlineBriefError=this.apiError(e,'Could not load offline research options.')}})}
  loadResearchAgentWorkspace(){
    if(this.researchAgentLoading)return;
    this.researchAgentLoading=true;this.researchAgentError='';
    this.api.researchAgentReadiness().subscribe({
      next:r=>{this.researchAgentReadiness=r;if(!r.supported_instruments.includes(this.researchAgentInstrument))this.researchAgentInstrument=r.supported_instruments[0]||'';this.researchAgentLoading=false},
      error:(e:any)=>{this.researchAgentLoading=false;this.researchAgentError=this.apiError(e,'Research Agent readiness is unavailable.')}
    });
    this.refreshResearchAgentTasks();
  }
  refreshResearchAgentTasks(){
    this.api.researchAgentTasks().subscribe({
      next:tasks=>this.researchAgentTasks=tasks,
      error:(e:any)=>this.researchAgentError=this.apiError(e,'Saved Research Agent tasks could not be loaded.')
    });
  }
  toggleResearchAgentDomain(domain:string,event:Event){
    const checked=(event.target as HTMLInputElement).checked;
    this.researchAgentDomains=checked
      ? [...new Set([...this.researchAgentDomains,domain])]
      : this.researchAgentDomains.filter(item=>item!==domain);
  }
  runResearchAgent(){
    const provider=this.selectedResearchProvider;
    if(!provider?.ready||this.researchAgentRunning||this.researchAgentSubmitting||!this.researchAgentObjective.trim()||!this.researchAgentDomains.length)return;
    this.researchAgentSubmitting=true;this.researchAgentError='';this.researchAgentTask=null;
    clearTimeout(this.researchAgentPollHandle);
    this.researchAgentSub=this.api.createResearchAgentTask({
      objective:this.researchAgentObjective.trim(),instrument:this.researchAgentInstrument,
      market:'NSE',exchange:'NSE',requested_domains:this.researchAgentDomains,
      evidence_mode:this.researchAgentEvidenceMode,execution_mode:provider.mode,provider:provider.id,
      routing:this.routing?{...this.routeOptions,request_id:crypto.randomUUID()}:undefined,
      use_history:this.researchAgentUseHistory
    }).subscribe({
      next:task=>{this.researchAgentTask=task;this.researchAgentSubmitting=false;this.refreshResearchAgentTasks();this.pollResearchAgentTask(task.task_id)},
      error:(e:any)=>{this.researchAgentSubmitting=false;this.researchAgentError=this.apiError(e,'Research task could not be started.')}
    });
  }
  pollResearchAgentTask(taskId:string){
    if(this.destroyed)return;
    this.researchAgentSub=this.api.researchAgentTask(taskId).subscribe({
      next:task=>{
        this.researchAgentTask=task;
        if(['COMPLETED','INSUFFICIENT_EVIDENCE','REJECTED','CANCELLED','FAILED','LIMIT_REACHED','STALE','PAUSED'].includes(task.status)){
          clearTimeout(this.researchAgentPollHandle);this.refreshResearchAgentTasks();
        }else this.researchAgentPollHandle=setTimeout(()=>this.pollResearchAgentTask(taskId),1000);
      },
      error:(e:any)=>{this.researchAgentError=this.apiError(e,'Research task status could not be refreshed.');clearTimeout(this.researchAgentPollHandle)}
    });
  }
  openResearchAgentTask(taskId:string){
    if(this.researchAgentRunning||this.researchAgentSubmitting)return;
    clearTimeout(this.researchAgentPollHandle);
    this.researchAgentSub?.unsubscribe();
    this.researchAgentTask=null;
    this.researchAgentError='';
    this.researchAgentSub=this.api.researchAgentTask(taskId).subscribe({
      next:task=>{this.researchAgentTask=task;if(!['COMPLETED','INSUFFICIENT_EVIDENCE','REJECTED','CANCELLED','FAILED','LIMIT_REACHED','STALE','PAUSED'].includes(task.status))this.pollResearchAgentTask(taskId)},
      error:(e:any)=>this.researchAgentError=this.apiError(e,'Saved Research Agent task could not be reopened.')
    });
  }
  cancelResearchAgentTask(){
    const task=this.researchAgentTask;
    if(!task||!['PENDING','PLANNING','RUNNING','PAUSED'].includes(task.status))return;
    this.researchAgentSubmitting=true;
    clearTimeout(this.researchAgentPollHandle);this.researchAgentSub?.unsubscribe();
    this.researchAgentSub=this.api.cancelResearchAgentTask(task.task_id).subscribe({
      next:result=>{this.researchAgentTask=result;this.researchAgentSubmitting=false;clearTimeout(this.researchAgentPollHandle);this.refreshResearchAgentTasks()},
      error:(e:any)=>{this.researchAgentSubmitting=false;this.researchAgentError=this.apiError(e,'Research task could not be cancelled.');this.pollResearchAgentTask(task.task_id)}
    });
  }
  toggleOfflineBriefDomain(domain:string,event:Event){const checked=(event.target as HTMLInputElement).checked;if(checked){if(!this.offlineBriefDomains.includes(domain))this.offlineBriefDomains=[...this.offlineBriefDomains,domain]}else this.offlineBriefDomains=this.offlineBriefDomains.filter(item=>item!==domain)}
  runOfflineBrief(){if(this.offlineBriefSubmitting||!this.offlineBriefObjective.trim()||!this.offlineBriefDomains.length)return;this.offlineBriefSubmitting=true;this.offlineBriefError='';this.offlineBriefTask=null;this.savedBriefMessage="";this.offlineBriefSub=this.api.submitOfflineResearchBrief({instrument:this.offlineBriefInstrument,market:'NSE',research_objective:this.offlineBriefObjective.trim(),requested_domains:this.offlineBriefDomains,include_synthetic:this.offlineDemo}).subscribe({next:r=>{this.offlineBriefTask=r;this.savedBriefId=r.task_id;this.savedBriefMessage='Task saved locally. Keep its ID to reopen after a refresh.';this.offlineBriefSubmitting=false},error:(e:any)=>{this.offlineBriefSubmitting=false;this.offlineBriefError=this.apiError(e,'Offline Research Brief could not be generated.')}})}
  loadBaselineResolutionPreview(){this.resolutionPreviewLoading=true;this.resolutionPreviewError='';this.api.baselineResolutionPreview().subscribe({next:r=>{this.resolutionPreview=r;this.resolutionPreviewLoading=false},error:(e:any)=>{this.resolutionPreview=null;this.resolutionPreviewLoading=false;this.resolutionPreviewError=this.apiError(e,'Could not validate the proposed baseline relationships.')}})}
  runToday(){if(this.running||this.apiWaiting)return;this.apiWaiting=true;this.api.runNow().pipe(timeout({first:20000})).subscribe({next:()=>{this.apiWaiting=false;this.running=true;this.message='Today’s intraday collection and research run started. The UI will refresh while the job is active.';this.pollIntradayStatus()},error:(e:any)=>{this.running=false;this.apiWaiting=false;this.message=this.apiError(e,'Could not start today’s run.')}})}
  toggleAuto(){this.api.setAuto(!this.auto).subscribe({next:a=>{this.auto=a.enabled;this.message=this.auto?'Auto Research preference ON':'Auto Research preference OFF'},error:(e:any)=>this.message=this.apiError(e,'Could not change Auto Research.')})}
  openDay(d:any){this.selectedDay=d.date;this.selectedStock=null;this.api.dayDetail(d.date).subscribe({next:x=>{this.day=x;this.loadDayReport()},error:(e:any)=>this.message=this.apiError(e,'Could not load this trading day.')});this.tab='days'}
  loadDayReport(){if(!this.selectedDay)return;this.api.dayBaselines(this.selectedDay).subscribe({next:r=>this.dayReport=r,error:(e:any)=>this.message=this.apiError(e,'Could not load baseline results.')})}
  openStock(s:any){if(!this.selectedDay)return;this.api.stockDetail(this.selectedDay,s.ticker).subscribe({next:x=>this.selectedStock=x,error:(e:any)=>this.message=this.apiError(e,'Could not load stock detail.')})}
  runDayEvaluation(){if(!this.selectedDay||this.evaluating)return;this.evaluating=true;this.api.runEvaluation(this.selectedDay).subscribe({next:r=>{this.evaluating=false;this.message=`${this.selectedDay}: ${r.evaluated_rows||0} baseline/day evaluations completed.`;this.loadDayReport();this.refreshAll()},error:(e:any)=>{this.evaluating=false;this.message=this.apiError(e,'Could not evaluate this day.')}})}
  runAllEvaluations(){if(this.evaluating)return;this.evaluating=true;this.api.runEvaluationAll().subscribe({next:r=>{this.evaluating=false;this.message=`Completed evaluation for ${r.evaluated_rows||0} baseline/day rows. Open a day to see positive/negative/pending results.`;this.refreshAll();if(this.selectedDay)this.loadDayReport()},error:(e:any)=>{this.evaluating=false;this.message=this.apiError(e,'Could not evaluate completed days.')}})}
  investigateDay(){if(!this.selectedDay)return;this.api.createDayResearch(this.selectedDay).subscribe({next:r=>this.message=`Research question created for ${this.selectedDay}. Proposal ${r.proposal_id} — V3.5 was not changed. Open AI Research to review it.`,error:(e:any)=>this.message=this.apiError(e,'Could not create research question.')})}
  openBaselineById(id:any){const b=this.baselines.find((item:any)=>item.baseline_id===id);if(b){this.openBaseline(b)}}
openBaseline(b:any){
    if(!b?.baseline_id)return;
    const request=this.baselineDetailBinding.begin();
    this.selectedBaseline=null;
    this.baselineReview=null;
    this.baselineModalOpen=false;
    this.api.baseline(b.baseline_id).subscribe({
      next:x=>{if(!this.baselineDetailBinding.isCurrent(request))return;this.selectedBaseline=x;this.baselineModalOpen=true;},
      error:(e:any)=>{if(!this.baselineDetailBinding.isCurrent(request))return;this.message=this.apiError(e,'Could not load baseline details.');}
    })
  }
  closeBaselineModal(){this.baselineDetailBinding.invalidate();this.baselineModalOpen=false;this.selectedBaseline=null;this.baselineReview=null;}
  openCandidate(c:any){this.freezePreviewBinding.invalidate();this.freezePreviewCandidate=null;this.selectedCandidate=c;this.candidateModalOpen=true;}
  closeCandidateModal(){this.freezePreviewBinding.invalidate();this.candidateModalOpen=false;this.selectedCandidate=null;this.freezePreviewCandidate=null;}
  reviewBaselineFromModal(){this.reviewBaseline();}

  reviewBaseline(){const id=this.selectedBaseline?.baseline?.baseline_id;if(!id)return;this.api.reviewBaseline(id).subscribe({next:r=>{this.baselineReview=r;this.message='Baseline health check completed: what to keep, add, remove or investigate is shown below.'},error:(e:any)=>this.message=this.apiError(e,'Could not review baseline.')})}
  deleteBaseline(b:any){if(b.baseline_id==='V3.5')return;if(!confirm(`Delete ${b.name}? This removes the candidate definition from the V7 workspace. Historical evidence files are not deleted.`))return;this.api.deleteBaseline(b.baseline_id).subscribe({next:()=>{this.message=`${b.baseline_id} deleted.`;this.selectedBaseline=null;this.refreshAll()},error:(e:any)=>this.message=this.apiError(e,'Could not delete baseline.')})}
  refreshCandidates(){this.busyCandidates=true;this.api.generateCandidates().subscribe({next:r=>{this.candidates=r.candidates||[];this.busyCandidates=false;this.message=`${this.candidates.length} candidate ideas found. Click any idea to understand the reasoning before freezing it.`},error:(e:any)=>{this.message=this.apiError(e,'Could not generate candidates.');this.busyCandidates=false}})}
  busyCandidates=false;
  freezeCandidate(c:any){
    if(!c)return;
    this.selectedCandidate=c;
    this.candidateModalOpen=true;
    this.freezePreviewCandidate=c;
    const requestToken=this.freezePreviewBinding.begin(c);
    this.api.previewCandidateFreeze(c).subscribe({
      next:report=>{
        if(!this.candidateModalOpen||!this.freezePreviewBinding.accept(requestToken,this.selectedCandidate,report))return;
        if(report.decision!=='UNIQUE_RULE_ELIGIBLE')
          this.message=`Baseline registration blocked: ${report.decision}. Review the pre-creation report.`;
      },
      error:(e:any)=>{
        if(!this.candidateModalOpen||!this.freezePreviewBinding.fail(requestToken,this.selectedCandidate))return;
        this.message=this.apiError(e,'Could not compare this rule with the baseline registry.');
      }
    });
  }
  confirmFreezeCandidate(){
    const candidate=this.freezePreviewCandidate;
    if(!candidate||candidate!==this.selectedCandidate||!this.candidateModalOpen||!this.freezePreviewBinding.canConfirm(candidate,this.candidateModalOpen,this.freezeSubmitting))return;
    this.freezeSubmitting=true;
    this.api.freezeCandidate(candidate).subscribe({
      next:b=>{
        this.freezeSubmitting=false;
        this.message=`${b.baseline_id} is now frozen for parallel observation. The registry was rechecked at persistence; freezing does not imply profitability.`;
        this.closeCandidateModal();
        this.refreshAll();
      },
      error:(e:any)=>{
        this.freezeSubmitting=false;
        this.message=this.apiError(e,'Could not freeze candidate.');
      }
    });
  }
  toggleCandidate(c:any){this.expandedCandidate=this.expandedCandidate===c?null:c}
  runResearchCycle(){
    if(this.researchRunning)return;
    this.researchRunning=true;
    this.api.researchCycle(this.autoFreeze).subscribe({
      next:r=>{
        this.cycle=r;
        this.researchRunning=false;
        this.message=r.status==='FAILED'
          ? `Research cycle could not complete: ${r.error||'see cycle details below.'}`
          : `Research cycle ${r.cycle_id} completed: ${r.candidate_count||0} ideas reviewed, ${r.frozen_count||0} automatically frozen.`;
        this.refreshAll(); this.refreshCandidates();
      },
      error:(e:any)=>{
        this.researchRunning=false;
        this.cycle={status:'FAILED',error:this.apiError(e,'Research cycle API failed.'),recommendations:[]};
        this.message='Research cycle failed safely. No baseline was changed.';
      }
    })
  }
  restoreChatState(){try{const raw=localStorage.getItem('intraday-v7-chat-state');if(raw){const state=JSON.parse(raw);if(Array.isArray(state.messages))this.chatMessages=state.messages;if(state.agentTask)this.agentTask=state.agentTask;if(state.chatMode==='agentic'||state.chatMode==='research-aware')this.chatMode=state.chatMode;this.agentSteps=this.agentTask?.steps||[]}}catch{this.message='Saved chat state could not be restored; starting a fresh visible chat.'}}
  persistChatState(){try{localStorage.setItem('intraday-v7-chat-state',JSON.stringify({messages:this.chatMessages.slice(-100),agentTask:this.agentTask,chatMode:this.chatMode,updatedAt:new Date().toISOString()}))}catch{this.message='Chat is working, but browser storage is unavailable; this conversation may not survive a reload.'}}
  refreshAgentWorkspace(){this.taskHistoryLoading=true;this.taskHistoryError='';this.api.aiTasks(50).subscribe({next:r=>{this.agentTasks=r.tasks||[];this.taskHistoryLoading=false},error:(e:any)=>{this.taskHistoryLoading=false;this.taskHistoryError=this.apiError(e,'Task ledger is unavailable.')}});this.api.aiGovernance().subscribe({next:g=>this.governance=g,error:()=>this.governance=null})}
  openTask(task:any){if(!task?.task_id)return;this.api.aiTask(task.task_id).subscribe({next:t=>{this.selectedTask=t;this.agentTask=t;this.agentSteps=t.steps||[];this.persistChatState()},error:(e:any)=>this.taskHistoryError=this.apiError(e,'Could not load task details.')})}
  continueTask(task:any){if(!task?.task_id)return;this.chatMode='agentic';this.chatInput=`Continue task ${task.task_id}. First inspect its saved checkpoints, completed steps, failures, and evidence. Do not repeat completed work unless verification shows it is necessary. Explain the proposed next action before any consequential change.`;this.selectedTask=task;this.tab='chat'}
  ask(){const q=this.chatInput.trim();if(!q||this.chatBusy)return;this.sendChat(q)}
  quick(q:string){this.tab='chat';this.chatInput='';this.sendChat(q)}
  sendChat(q:string,mode=this.chatMode){this.chatMessages.push({role:'user',content:q});this.persistChatState();this.chatInput='';this.chatBusy=true;const request=mode==='agentic'?this.api.agenticResearch(q,this.chatMessages.slice(-10),this.selectedTask?.task_id||undefined,this.lab):this.api.chat(q,this.chatMessages.slice(-10),mode);request.subscribe({next:r=>{this.chatMessages.push({role:'assistant',content:r.answer,meta:r.provider,mode:r.mode,retrieval:r.retrieval,presentation:r.presentation,task:r.task});if(r.task){this.agentTask=r.task;this.agentSteps=r.task.steps||[];this.selectedTask=r.task;this.refreshAll();this.refreshCandidates();this.refreshAgentWorkspace()}this.persistChatState();this.chatBusy=false},error:(e:any)=>{this.chatMessages.push({role:'assistant',content:'The research request could not be completed by the backend. '+this.apiError(e,'Unknown API error')+'\n\nCheck that the V7 backend is running on http://127.0.0.1:8000.'});this.persistChatState();this.chatBusy=false}})}
  runAgenticFromChat(){const q=this.chatInput.trim();if(!q||this.chatBusy)return;this.sendChat(q,'agentic')}
  setChatMode(mode:'research-aware'|'agentic'){this.chatMode=mode;this.persistChatState()}
  apiError(e:any,fallback:string){return e?.error?.detail||e?.error?.message||e?.message||fallback}

  chatStateClass(status:any){const s=String(status||'').toUpperCase();if(s==='POSITIVE')return 'state-positive';if(s==='NEGATIVE')return 'state-negative';if(s==='NO_SIGNAL')return 'state-nosignal';if(s==='PENDING')return 'state-pending';if(s==='STALE')return 'state-stale';if(s==='FAILED'||s==='UNKNOWN')return 'state-failed';if(s==='NOT_STARTED')return 'state-notstarted';return 'state-flat'}
  formatChatContent(value:any):string{
    const escape=(x:string)=>x.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\"/g,'&quot;').replace(/'/g,'&#39;');
    // Some older backend/provider responses double-escape newlines. Normalize both
    // real line breaks and the literal two-character sequence \\n before parsing.
    const normalized=String(value??'').replace(/\r/g,'').replace(/\\n/g,'\n').replace(/\\r/g,'');
    const escaped=escape(normalized);
    const inline=(x:string)=>x.replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*(.+?)\*/g,'<em>$1</em>');
    const lines=escaped.split('\n');let html='';let list:'ul'|'ol'|null=null;
    const closeList=()=>{if(list){html+=`</${list}>`;list=null}};
    for(const raw of lines){let line=raw.trim();if(!line){closeList();continue;}
      // Normalize the bullet glyph used by legacy daily-comparison responses.
      if(line.startsWith('• ')) line='- '+line.slice(2);
      const heading=line.match(/^(#{1,3})\s+(.+)$/);
      if(heading){closeList();const tag=heading[1].length===1?'h3':heading[1].length===2?'h4':'h5';html+=`<${tag}>${inline(heading[2])}</${tag}>`;continue;}
      if(/^Daily baseline comparison\s+[—-]/i.test(line)){closeList();html+=`<h3>${inline(line)}</h3>`;continue;}
      if(/^Baselines in scope:/i.test(line)){closeList();html+=`<p class=\"chat-summary\"><strong>${inline(line)}</strong></p>`;continue;}
      if(/^(Positive after cost:|\*\*Positive:)/i.test(line)){closeList();html+=`<p class=\"chat-status-summary\">${inline(line)}</p>`;continue;}
      const bullet=line.match(/^[-*]\s+(.+)$/);const numbered=line.match(/^\d+[.)]\s+(.+)$/);
      if(bullet||numbered){const next=bullet?'ul':'ol';if(list!==next){closeList();list=next;html+=`<${list}>`;}html+=`<li>${inline((bullet||numbered)![1])}</li>`;continue;}
      closeList();html+=`<p>${inline(line)}</p>`;
    }closeList();return html;
  }
  handleEnter(e:KeyboardEvent){if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();this.ask()}}
  percent(v:any){const n=Number(v);return isFinite(n)?Math.max(0,Math.min(100,n)):0}
  barHeight(v:any){const n=Number(v)||0;return Math.max(8,Math.min(120,Math.abs(n)*500))}
  barClass(v:any){return Number(v)>=0?'positive':'negative'}
  sparkPoints(series:any[]){if(!series?.length)return '';const vals=series.map(x=>Number(x.price)||0);const min=Math.min(...vals),max=Math.max(...vals);const span=max-min||1;return vals.map((v,i)=>`${(i/(vals.length-1||1))*100},${95-((v-min)/span)*85}`).join(' ')}
  signalPoint(series:any[],signal:any){const pts=series||[];const idx=pts.findIndex(x=>String(x.time)===String(signal.timestamp));if(idx<0)return null;const vals=pts.map(x=>Number(x.price)||0),min=Math.min(...vals),max=Math.max(...vals),span=max-min||1;return {x:(idx/(pts.length-1||1))*100,y:95-((vals[idx]-min)/span)*85}}
  trackById(_:number,x:any){return x?.baseline_id||x?.candidate_id||x?.title||_}
}

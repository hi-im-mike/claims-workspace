const operationId = 'op-note-10428-01';
const eventDetails = [
  {id:'intake', lane:'live', name:'Legacy intake', system:'Legacy adapter', stamp:'Jun 1 · 09:12', type:'legacy.claim.created', route:'Employer first report → Legacy claim → Adapter snapshot', tip:'The live adapter reads today’s official claim. The reporting warehouse refreshes separately.', payload:{claim_id:'FL-10428',jurisdiction:'FL',injury_on:'2026-06-01',employer_notified_on:'2026-06-01',claim_version:1}, eval:['Authorization boundary','Attempt to read a claim assigned to a different client. Expect no claim data.']},
  {id:'document', lane:'live', name:'Clinic note added', system:'Legacy change feed', stamp:'Jun 9 · 08:39', type:'legacy.document.added', route:'Clinic upload → Legacy document manifest → Adapter change feed or poll → Indexing queue', tip:'The clinic note reaches the workbench at 08:39. The 02:00 Fabric refresh only covers activity through June 8.', payload:{claim_id:'FL-10428',document_id:'CLINIC-0609',document_version:1,document_type:'clinic_work_status',added_at:'2026-06-09T08:39:00-04:00',claim_version:7}, eval:['Same-day freshness','Add a document to the legacy claim. Expect legacy.document.added with the new claim version and an indexing job before the next Fabric refresh.']},
  {id:'indexing', lane:'live', name:'OCR & indexing', system:'RabbitMQ + Postgres', stamp:'Jun 9 · 08:41', type:'document.indexed', route:'Indexing queue → RabbitMQ → OCR worker → Postgres search', tip:'The broker carries references. The worker retrieves the authorized document and indexes its pages.', payload:{job:{document_id:'CLINIC-0609',version:1,claim_version:7},result:{pages_indexed:1,source:'legacy',search:'full_text + pgvector'}}, eval:['Duplicate delivery','Replay the same document ID, version, and page. Expect one indexed row.']},
  {id:'evidence', lane:'live', name:'Evidence extraction', system:'pgvector + LLM', stamp:'Jun 9 · 08:43', type:'review.fact.proposed', route:'Claim-scoped search → Cited excerpt → Model → Candidate facts', tip:'The model proposes dates and source references. The rules engine uses verified facts.', payload:{input:{source:{document_id:'CLINIC-0609',page:1},excerpt:'No shifts worked since June 1. Continue off-work restriction.'},output:{work_status:'off_work',start_on:'2026-06-01',through_on:'2026-06-09',source_page:1}}, eval:['Citation grounding','Check that the cited page supports the extracted interval and missing facts are surfaced.']},
  {id:'rules', lane:'live', name:'Florida rules', system:'Versioned rules engine', stamp:'Jun 9 · 08:44', type:'obligation.calculated', route:'Verified dates → Florida rule → Deadline and prerequisite status', tip:'The date is a deterministic rule output. The model supplies evidence candidates with page links.', payload:{inputs:{notice_on:'2026-06-01',disability_start_on:'2026-06-01',disability_verified_through:'2026-06-09'},result:{branch:'immediate_continuous',first_payment_due:'2026-06-15',blocker:'employer_payroll_pending',rule_version:'FL-440.20(2)(a)-v1'}}, eval:['Rule branching','Replay three fixtures. Continuous (notice June 1, off work June 1–9 verified): expect first_payment_due 2026-06-15. Delayed as of June 9 (off work from June 5, only June 5–9 verified): expect the delayed branch, no due date, and an evidence request for disability through June 12. Delayed once verified through June 12: expect first_payment_due 2026-06-18 (compliance to confirm).']},
  {id:'review', lane:'live', name:'Human review', system:'Workbench + FastAPI', stamp:'Jun 9 · 08:45', type:'review.prepared', route:'Evidence + obligation → Adjuster queue → Draft and approval', tip:'The authorized adjuster reviews and edits the note. The supervisor sees the exception and owner.', payload:{claim_id:'FL-10428',priority:'deadline_review',next_action:'request_payroll',assigned_to:'Jordan Lee',draft_ref:'draft/FL-10428/1',claim_version:7}, eval:['Stale approval','Approve a draft, then edit it. Expect a new draft_sha256, a void approval, and no write-back until the adjuster approves again.']},
  {id:'writeback', lane:'live', name:'Legacy write-back', system:'Audit + legacy adapter', stamp:'Jun 9 · on approval', type:'legacy.note.appended', events:['review.approved','legacy.note.appended'], route:'Approved text → review.approved → append_claim_note (command) → Legacy receipt → legacy.note.appended', tip:'The command runs under a scoped app identity. The same operation ID follows the note through retries and reconciliation.', payload:{state:'awaiting_approval',claim_id:'FL-10428',claim_version:7,on_approval:{event:'review.approved',binds:['draft_sha256','claim_version']},then:{command:'append_claim_note',operation_id:operationId}}, eval:['Retry reconciliation','Simulate a timeout after the note commits. Expect legacy.note.unconfirmed, a reconcile by operation_id before any retry, the original receipt, and one official note.']},
  {id:'fabric', lane:'batch', name:'Fabric refresh', system:'OneLake + scheduled sync', stamp:'Jun 9 · 02:00', type:'fabric.refresh.completed', route:'Legacy reporting extract → Fabric tables → Aggregate measures', tip:'This sample refresh contains history through June 8. June 9 operational events appear after a later refresh.', payload:{refreshed_at:'2026-06-09T02:00:00-04:00',source_through:'2026-06-08',tables:['claim_obligations','review_events']}, eval:['Freshness and lineage','Check that rows after the reporting watermark stay out of the June 8 snapshot.']},
  {id:'risk', lane:'batch', name:'Risk scoring', system:'Fabric + MLflow · shadow', stamp:'Jun 9 · example run', type:'risk_score.shadow.computed', route:'Point-in-time Fabric features → MLflow model → QA monitoring', tip:'The sample model estimates 30-day supervisor escalation. This shadow score is for QA evaluation.', outcome:'A synthetic, pre-review feature row illustrates what a historical scoring job would consume and return. Compare calibration and alert workload before considering release.', control:'Train with point-in-time features and delayed outcome labels. Compare to a baseline on held-out periods and monitor calibration by jurisdiction.', payload:{input:{as_of:'2026-06-08',jurisdiction:'FL',days_open:7,prerequisite_missing:true,prior_escalations:0},output:{target:'supervisor_escalation_within_30_days',score:0.34,model_version:'shadow-demo-v1',mode:'evaluation_only'}}, eval:['Feature leakage','Reject any feature first observed after the scoring date. Measure calibration and precision against mature labels.']},
  {id:'scorecard', lane:'batch', name:'Leadership analytics', system:'Scorecard + live exceptions', stamp:'Through Jun 8', type:'scorecard.snapshot.published', route:'Fabric aggregates → Leadership trends · Live API → Exception preview', tip:'The scorecard shows historical trends and a separately labeled live exception preview.', outcome:'Management gets weekly performance by jurisdiction. Today’s exception comes from the operational workbench with claimant details redacted.', control:'Apply approved portfolio scope and use eligible due actions as the on-time denominator. Restrict claim drill-down and incident detail.', payload:{period_ending:'2026-06-08',jurisdiction:'all',on_time_actions:192,eligible_due_actions:200,on_time_pct:96,median_review_minutes:11,open_eo_reviews:2}, eval:['KPI reconciliation','Verify 192 ÷ 200 = 96%, reconcile to legacy completion timestamps, and confirm output contains no claim identifiers.']}
];
const stageIndex = id => eventDetails.findIndex(item => item.id === id);
const weeks = ['May 11','May 18','May 25','Jun 1','Jun 8'];
const portfolio = {
  FL:{due:[78,82,86,91,100],onTime:[69,74,79,85,94],minutes:[16,15,13,12,11],eo:[2,1,2,1,1]},
  GA:{due:[43,45,49,50,50],onTime:[40,43,47,49,49],minutes:[15,14,13,12,10],eo:[1,1,1,1,1]},
  Other:{due:[47,47,48,49,50],onTime:[44,45,46,47,49],minutes:[14,13,12,12,11],eo:[0,0,0,1,0]}
};
const trendMetrics = {
  onTime:{label:'On-time actions',max:100,unit:'%',caption:'Completed on time ÷ eligible due actions'},
  minutes:{label:'Median handling time',max:20,unit:' min',caption:'Median active review time across sampled reviews'},
  eo:{label:'Open E&O reviews',max:4,unit:'',caption:'Open reviews at each weekly snapshot'}
};
const overallMinutes = [15,14,13,12,11];
function weeklyFigure(region, i) {
  if (region!=='all') {
    const group=portfolio[region];
    return {due:group.due[i],onTime:group.onTime[i],minutes:group.minutes[i],eo:group.eo[i]};
  }
  const groups=Object.values(portfolio);
  return {due:groups.reduce((n,g)=>n+g.due[i],0),onTime:groups.reduce((n,g)=>n+g.onTime[i],0),minutes:overallMinutes[i],eo:groups.reduce((n,g)=>n+g.eo[i],0)};
}
function trendValue(metric, figure) {
  return metric==='onTime'?Math.round(100*figure.onTime/figure.due):figure[metric];
}
function chartOptions(values, selected) {
  return values.map(([value,label])=>'<option value="'+value+'" '+(value===selected?'selected':'')+'>'+esc(label)+'</option>').join('');
}
function trendView() {
  const metric=trendMetrics[state.metric];
  const figure=weeklyFigure(state.region,state.week);
  const bars=weeks.map((week,i)=>{
    const v=trendValue(state.metric,weeklyFigure(state.region,i));
    const label='Week ending '+week+', '+v+metric.unit;
    return '<button class="bar-button" style="--bar-height:'+100*v/metric.max+'%" data-week="'+i+'" aria-label="'+esc(label)+'" aria-pressed="'+(i===state.week)+'" title="'+esc(label)+'"><span class="bar-value" aria-hidden="true">'+v+metric.unit+'</span><span class="bar-fill" aria-hidden="true"></span></button>';
  }).join('');
  const summary='Week ending '+weeks[state.week]+' · '+trendValue(state.metric,figure)+metric.unit+(state.metric==='onTime'?' · '+figure.onTime+' of '+figure.due+' actions completed on time':'');
  return '<section class="panel trend" id="leadership-trends" aria-label="Leadership trends"><div class="trend-head"><div><h2>Leadership trends</h2><p class="chart-note">'+metric.caption+' · Illustrative weekly snapshots, labeled by week ending</p></div><div class="actions"><label for="chart-metric">Metric<select id="chart-metric" aria-label="Metric">'+chartOptions(Object.entries(trendMetrics).map(([key,value])=>[key,value.label]),state.metric)+'</select></label><label for="chart-region">Jurisdiction<select id="chart-region" aria-label="Jurisdiction">'+chartOptions([['all','All jurisdictions'],['FL','Florida'],['GA','Georgia'],['Other','Other jurisdictions']],state.region)+'</select></label></div></div>'+
    '<div class="bar-chart" role="group" aria-label="'+esc(metric.label)+' by week"><div class="axis" aria-hidden="true">'+[1,.75,.5,.25,0].map(r=>'<span>'+r*metric.max+'</span>').join('')+'</div><div class="bars">'+bars+'</div><div class="chart-weeks" aria-hidden="true">'+weeks.map(w=>'<span>'+w+'</span>').join('')+'</div></div><p class="chart-insight" role="status">'+esc(summary)+'</p></section>';
}
function redrawTrend(focusSelector) {
  byId('leadership-trends').outerHTML=trendView();
  document.querySelector(focusSelector)?.focus();
}
function detailedTraceAccess() {
  return state.role==='supervisor' || state.role==='qa' || (state.role==='adjuster' && canSee(claims[0]));
}
const stageEvents = item => item.events || [item.type];
function writebackPayload(item) {
  if (!state.receipt) return item.payload;
  return {
    'review.approved':{claim_id:'FL-10428',claim_version:7,draft_sha256:state.noteSha,approved_by:'Jordan Lee',operation_id:operationId},
    'append_claim_note (command)':{operation_id:operationId,claim_id:'FL-10428',claim_version:7,draft_sha256:state.noteSha,identity:'app/workbench-writeback'},
    'legacy.note.appended':{operation_id:operationId,legacy_receipt:state.receipt}
  };
}
function wirePayload(index) {
  const item=eventDetails[index];
  if(state.role==='platform') return {event:stageEvents(item).join(', '),layer:item.system,status:item.id==='writeback'&&!state.receipt?'awaiting_approval':'simulated',scope:'service_metadata'};
  if(!detailedTraceAccess()&&item.lane==='live') return {event:stageEvents(item).join(', '),visibility:'aggregate_only',destination:item.id==='rules'||item.id==='review'?'supervisor_exception_queue':'operations_event_stream'};
  if(!detailedTraceAccess()&&item.id==='risk') return {job:item.type,mode:'evaluation_only',audience:'QA monitoring',features:'restricted',predictions:'restricted'};
  if(item.id==='review') return {...item.payload,assigned_to:state.owner,next_action:state.payrollReady?'review_wages':'request_payroll'};
  if(item.id==='rules'&&state.payrollReady) return {...item.payload,result:{...item.payload.result,blocker:null}};
  if(item.id==='writeback') return writebackPayload(item);
  return item.payload;
}
const mapZones = {
  legacy:{name:'Legacy boundary · on site', short:'On site'},
  live:{name:'Live claim processing', short:'Live'},
  review:{name:'Review & approval', short:'Review'},
  batch:{name:'Scheduled analytics · about 24 h behind', short:'Analytics · 24 h behind'}
};
const mapNodes = [
  {id:'legacy', zone:'legacy', name:'Legacy claims system', short:'Legacy system', tech:'System of record', desc:'The official claim, its documents, and its notes stay here. Payment remains in the legacy workflow.'},
  {id:'adapter', zone:'legacy', name:'Legacy adapter', short:'Adapter', tech:'On site · change feed or poll', desc:'Checks the signed-in user’s scope, reads the live claim snapshot and document manifest, and queues new documents by ID the same day.'},
  {id:'writeback', zone:'legacy', name:'Write-back adapter', short:'Write-back', tech:'Scoped app identity', desc:'After approval, sends append_claim_note once with a stable operation_id and stores the legacy receipt.'},
  {id:'reconcile', zone:'legacy', name:'Reconciliation job', short:'Reconcile', tech:'Runs on a write-back timeout', desc:'After a timeout that may have committed, reconciles by operation_id before any retry, so the claim gets one official note.'},
  {id:'rabbit', zone:'live', name:'RabbitMQ', short:'RabbitMQ', tech:'Queues in the private network', desc:'Carries jobs between services. Messages hold claim and document references. Excerpts and draft text stay in restricted stores.'},
  {id:'indexer', zone:'live', name:'OCR & indexing worker', short:'OCR & index', tech:'Document Intelligence or local OCR', desc:'Retrieves the authorized document, extracts its text, and indexes each page with its version and claim permissions. A duplicate message doesn’t add a duplicate page.'},
  {id:'postgres', zone:'live', shape:'db', name:'Postgres + pgvector', short:'Postgres', tech:'Workflow state and claim search', desc:'Holds reviews, approvals, and receipts, plus full-text and vector search over indexed pages, scoped to the claim.'},
  {id:'extractor', zone:'live', name:'Evidence extraction', short:'Extraction', tech:'Claim-scoped search + LLM', desc:'Sends the minimum cited excerpt to the model, which proposes candidate facts with page links. Conflicts go to the adjuster.'},
  {id:'rules', zone:'live', name:'Rules engine', short:'Rules', tech:'Versioned state rules', desc:'Turns verified facts into a deadline or review outcome with a versioned rule (FL-440.20(2)(a)-v1). The date is a deterministic rule output.'},
  {id:'api', zone:'review', name:'Workbench API', short:'API', tech:'FastAPI · review orchestrator', desc:'Prepares reviews, enforces claim scope on the server, and records approvals before anything is written back.'},
  {id:'ui', zone:'review', name:'Adjuster review', short:'Review UI', tech:'React · human approval', desc:'The adjuster checks the source and deadline, edits the note, and approves. Approval binds draft_sha256 and claim_version. Any edit voids it.'},
  {id:'fabric', zone:'batch', shape:'db', name:'Microsoft Fabric', short:'Fabric', tech:'Off the critical path', desc:'Scheduled reporting extract, about 24 hours behind. The Jun 9 02:00 refresh covers activity through Jun 8.'},
  {id:'risk', zone:'batch', name:'Shadow risk scoring', short:'Shadow risk', tech:'MLflow · evaluation only', desc:'Scores 30-day supervisor escalation from point-in-time Fabric features. The score is for QA evaluation.'},
  {id:'scorecard', zone:'batch', name:'Department scorecard', short:'Scorecard', tech:'Fabric aggregates + live exceptions', desc:'Weekly measures by jurisdiction from Fabric, with a separately labeled live exception preview from the workbench API.'}
];
const mapFlows = {
  intake:{active:'adapter', packets:[{event:'legacy.claim.created', path:['legacy','adapter','api']}]},
  document:{active:'adapter', packets:[{event:'legacy.document.added', path:['legacy','adapter','rabbit']}]},
  indexing:{active:'indexer', packets:[{event:'document.indexed', path:['rabbit','indexer','postgres']}]},
  evidence:{active:'extractor', packets:[{event:'review.fact.proposed', path:['postgres','extractor','api']}]},
  rules:{active:'rules', packets:[{event:'obligation.calculated', path:['postgres','rules','api']}]},
  review:{active:'api', packets:[{event:'review.prepared', path:['api','ui']}]},
  writeback:{active:'writeback', packets:[{event:'review.approved', path:['ui','api','writeback']},{event:'append_claim_note', command:true, path:['writeback','legacy']},{event:'legacy.note.appended', path:['legacy','writeback','api']},{event:'legacy.note.unconfirmed', branch:true, path:['writeback','reconcile']}]},
  fabric:{active:'fabric', packets:[{event:'fabric.refresh.completed', path:['legacy','fabric']}]},
  risk:{active:'risk', packets:[{event:'risk_score.shadow.computed', path:['fabric','risk']}]},
  scorecard:{active:'scorecard', packets:[{event:'scorecard.snapshot.published', path:['fabric','scorecard']}]}
};
function catalogEntry(type) {
  for (const group of proposalData.groups) {
    const item=group.items.find(entry=>entry.type===type);
    if (item) return item;
  }
  const cmd=proposalData.commands.find(entry=>entry.name===type);
  return {type:cmd.name,kind:'Command',producer:cmd.issuer,identity:cmd.identity,consumers:'Legacy claims system',trigger:cmd.when};
}
function eventPayload(index, type) {
  const payload=wirePayload(index);
  if (payload.event) {
    const {event,...rest}=payload;
    return type==='append_claim_note'?{command:type,...rest}:{event:type,...rest};
  }
  if (type==='legacy.note.unconfirmed') return {operation_id:operationId,claim_id:'FL-10428',claim_version:7};
  return payload[type==='append_claim_note'?'append_claim_note (command)':type]||payload;
}
function stageOutcome(index) {
  const item=eventDetails[index];
  const legacy=steps.find(s=>s.stages.includes(item.id));
  const full=detailedTraceAccess();
  if(state.role==='platform') return 'Inspect the event type, component, and status for this stage. This role sees service metadata.';
  if(!full) return legacy?.manager||'QA monitors the shadow scoring job. Leadership sees approved aggregate reporting.';
  if(item.id==='writeback'&&state.receipt) return 'The adjuster approved the exact note text at claim version 7. The adapter ran append_claim_note once and the simulated legacy system returned a receipt. View it in the payload or the claim Activity tab.';
  return item.outcome||legacy?.outcome;
}
function stageControl(index) {
  const item=eventDetails[index];
  return item.control||steps.find(s=>s.stages.includes(item.id)).control;
}
function stageCheck(index) {
  return detailedTraceAccess() ? eventDetails[index].eval : state.role==='platform' ? ['Operational check','Verify timestamps, delivery status, and redacted service telemetry.'] : ['Reporting check','Reconcile the approved aggregate measures and verify that claim-level details are restricted.'];
}
const mapNodeName = id => mapNodes.find(node=>node.id===id).name;
function mapFallbackList() {
  return '<p class="map-fallback-note">The 3D map can’t run in this browser, so here are the same steps as a list.</p><ol class="map-fallback-list">'+eventDetails.map(item=>
    '<li><div class="map-fallback-head"><strong>'+esc(item.name)+'</strong><time>'+esc(item.stamp)+'</time></div><ul>'+mapFlows[item.id].packets.map(packet=>{
      const entry=catalogEntry(packet.event);
      return '<li><code>'+esc(packet.event)+'</code> <span class="event-kind">'+esc(entry.kind)+(packet.branch?' · on timeout':'')+' · '+esc(packet.path.map(mapNodeName).join(' → '))+'</span></li>';
    }).join('')+'</ul></li>'
  ).join('')+'</ol>';
}
function infrastructureView() {
  const dots=eventDetails.map((item,i)=>'<li><button class="map-dot'+(item.lane==='batch'?' batch':'')+'" data-map="goto" data-stage="'+i+'" aria-label="Step '+(i+1)+': '+esc(item.name)+'">'+(i+1)+'</button></li>').join('');
  return '<div class="wrap"><div class="infra-head"><div><div class="eyebrow">Infrastructure map · Simulated</div><h1 id="map-title" tabindex="-1">Inside the claim workflow</h1><p class="sub" id="map-scope">'+esc(profiles[state.role].scope)+'</p></div><div class="actions">'+action('Event catalog & stacks','show-proposal','cover')+action('Back to workbench','back','cover')+'</div></div>'+
    '<section class="map-shell is-loading" id="map-shell" aria-label="Infrastructure map"><div class="map-main">'+
      '<div class="map-caption" id="map-caption"></div>'+
      '<div class="map-controls" role="group" aria-label="Playback">'+
        '<button class="wire-tab" data-map="restart"><span aria-hidden="true">↺ </span>Restart</button>'+
        '<button class="wire-tab" data-map="prev" aria-label="Previous step"><span aria-hidden="true">‹ </span>Prev</button>'+
        '<button class="cover map-play" data-map="play">Play</button>'+
        '<button class="wire-tab" data-map="next" aria-label="Next step">Next<span aria-hidden="true"> ›</span></button>'+
        '<button class="wire-tab" data-map="speed" aria-label="Playback speed">1×</button>'+
        '<button class="wire-tab" data-map="view">Reset view</button>'+
      '</div>'+
      '<div class="map-stage" id="map-stage"><p class="map-loading">Loading the 3D map…</p></div>'+
      '<ol class="map-dots" aria-label="Steps">'+dots+'</ol>'+
      '<p class="map-hint">Drag to orbit. Scroll or pinch to zoom. Right-drag or two-finger drag to pan. Select a block or a packet to inspect it.</p>'+
      '<div id="map-fallback" hidden>'+mapFallbackList()+'</div>'+
    '</div><aside class="map-inspector" id="map-inspector" aria-label="Inspector"></aside></section></div>';
}
let mapLoad=null;
function showMapFallback() {
  const shell=byId('map-shell');
  if (!shell || shell.classList.contains('is-3d')) return;
  shell.className='map-shell is-fallback';
  byId('map-fallback').hidden=false;
}
function syncMap() {
  if (!state.infraOpen || state.infrastructureView!=='map') { window.claimMap?.setActive(false); return; }
  if (!mapLoad) {
    const timer=setTimeout(showMapFallback,10000);
    mapLoad=import('./infra-map.js').then(module=>{ if(!module.mount(byId('map-view'))) showMapFallback(); }).catch(showMapFallback).finally(()=>clearTimeout(timer));
  }
  mapLoad.then(()=>window.claimMap?.setActive(state.infraOpen && state.infrastructureView==='map'));
}
function refreshMap() {
  byId('map-scope').textContent=profiles[state.role].scope;
  window.claimMap?.refresh();
}
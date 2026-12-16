import { getJson } from './api.js';
import { getLocale, t } from './i18n.js';
import { formatDate, formatNumber, formatTimestamp } from './format.js';
import { extractRunSourceCoverage } from './run-history-coverage.js';
import { currentWorkspace } from './workspace-manager.js';
import { listWorkspaceRunHistory, readWorkspaceRunDetail } from './workspace-run-history.js';
import { resumeWorkspaceFetchIntoWorkspace } from './workspace-fetch.js';

const $ = (selector) => document.querySelector(selector);
const number = (value) => formatNumber(value, getLocale());
const date = (value) => formatDate(value, getLocale());
const timestamp = (value) => { const rendered = formatTimestamp(value, getLocale()); return rendered === '—' ? rendered : rendered + ' · ' + t('time.local'); };
const element = (tag, text = null, className = '') => {
  const node = document.createElement(tag);
  if (text !== null && text !== undefined) node.textContent = String(text);
  if (className) node.className = className;
  return node;
};
const getErrorMessage = (error, fallback) => error && typeof error.message === 'string' ? error.message : t(fallback);

export function collectionProcessingEvidence(item) {
  if (!item || typeof item !== 'object') return null;
  const status = item.collection_processing_status || item.processing_status
    || (item.run_type === 'COLLECTION_PROCESSING' ? item.status : null);
  if (typeof status !== 'string' || !status) return null;
  const candidate = item.collection_error_code
    || (item.run_type === 'COLLECTION_PROCESSING' ? item.error_code : null)
    || (status === 'MODEL_UNAVAILABLE' ? item.error_code : null);
  return {
    status,
    stage: status === 'PROCESSING' && [
      'CLEANING', 'EXTRACTING_KEYWORDS', 'CLASSIFYING',
      'ANALYZING_SEMANTIC_MEANING', 'ANALYZING_SEMANTIC_MEANING_CONTINUATION',
      'ANALYZING_SEMANTIC_MEANING_BATCH', 'ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION',
      'MATCHING_EXISTING_COLLECTIONS', 'SAVING_RESULTS',
    ].includes(item.stage) ? item.stage : null,
    errorCode: typeof candidate === 'string' && /^[A-Z0-9_]{1,64}$/.test(candidate)
      ? candidate : null,
  };
}

function collectionStageLabel(stage) {
  const key = `runs.collection-phase.${stage}`;
  const value = t(key);
  return value === key ? null : value;
}

export function initializeRunHistory({ localizedRunType, localizedRunMode, localizedRunOutcome, localizedSourceName, localizedStatus, onResumeRecovery }) {
  const state = { runHistoryOffset: 0, runHistoryCursor: null, runHistoryDetailSequence: 0, runHistoryDetailId: null, runHistoryDetailItem: null, runHistoryDetailTrigger: null };
  let searchTimer, listSequence = 0;
async function loadRunHistory({ append = false } = {}) {
  const root = $('#run-history');
  if (!root) return;
  const sequence = ++listSequence;
  root.setAttribute('aria-busy','true');$('#run-history-loading').hidden=false;
  if (!append) { state.runHistoryOffset = 0; state.runHistoryCursor = null; }
  const params = new URLSearchParams({ limit: '20' });
  params.set('cursor', state.runHistoryCursor || '');
  const q = $('#run-history-search')?.value.trim() || '';
  const status = $('#run-history-status')?.value || '';
  if (q) params.set('q', q); if (status) params.set('status', status);
  try {
    const workspace = currentWorkspace();
    const data = workspace
      ? await listWorkspaceRunHistory(workspace.root, {
        query: q, status, offset: append ? state.runHistoryOffset : 0, limit: 20,
      })
      : await getJson('/api/v1/runs/history?' + params.toString(), { locale: getLocale() });
    if (sequence !== listSequence) return;
    if (!append) root.replaceChildren();
    const headers=[t('runs.date'),t('runs.type'),t('runs.sources'),t('runs.status'),t('runs.records'),t('runs.duration'),t('runs.mode'),t('runs.outcome'),t('runs.actions')];
    let table = root.querySelector('table');
    if (!table) {
      table = element('table', null, 'data-table'); const thead=element('thead'); const tr=element('tr');
      headers.forEach(label=>tr.append(element('th',label)));
      const wrap=element('div',null,'table-wrap');
      thead.append(tr); table.append(thead,element('tbody')); wrap.append(table); root.append(wrap);
    }
    if (!append && !workspace && data.history_truncated) root.append(element('p', t('runs.history-limited'), 'fine-print'));
    else if (!append && data.manual_history_status === 'PARTIAL') root.append(element('p', t('runs.manual-history-partial'), 'fine-print'));
    else if (!append && data.manual_history_status === 'LOCAL_LEDGER_ONLY') root.append(element('p', t('runs.manual-history-unavailable'), 'fine-print'));
    else if (!append && data.manual_history_status === 'CURSOR_UNAVAILABLE') root.append(element('p', t('runs.manual-history-cursor-unavailable'), 'fine-print'));
    const body=table.querySelector('tbody');
    (data.items || []).forEach(run => {
      const tr=element('tr');
      const received=run.received_record_count ?? run.available;
      const retained=run.retained_keyword_count ?? run.processed;
      const recordSummary=[received == null ? null : `${t('runs.received')}: ${number(received)}`,
        retained == null ? null : `${t('runs.retained')}: ${number(retained)}`,
        run.rejected_record_count == null ? null : `${t('runs.rejected')}: ${number(run.rejected_record_count)}`].filter(Boolean).join(' · ') || '—';
      const duration=Number.isFinite(run.duration_seconds) && run.duration_seconds >= 0
        ? `${number(run.duration_seconds)} ${t('runs.duration-seconds')}` : t('runs.duration-unavailable');
      const outcomeStatus=run.outcome_status || run.status;
      const processing=collectionProcessingEvidence(run);
      const processingStage = processing?.stage ? collectionStageLabel(processing.stage) : null;
      const processingSummary=processing
        ? t('runs.collection-processing-summary', {
          status: localizedStatus('status.', processing.status),
          ...(processingStage ? {phase: ` · ${processingStage}`} : {}),
        }) : null;
      const outcome=[localizedRunOutcome(run),processingSummary].filter(Boolean).join(' · ');
      const values=[run.run_at ? timestamp(run.run_at) : '—',localizedRunType(run.run_type), (run.sources || []).map(localizedSourceName).join(', ') || '—',localizedStatus('status.',outcomeStatus),recordSummary,duration,localizedRunMode(run.mode),outcome];
      tr.className='run-history-entry';
      values.forEach((value,index)=>{const cell=element('td',index===3?'':value);cell.dataset.label=headers[index];if(index===3){const badge=element('span',value,'run-history-status');badge.dataset.status=outcomeStatus || 'UNKNOWN';cell.append(badge);}tr.append(cell);});
      const actions=element('td');
      if (run.fetch_id) {
        const button=element('button',t('runs.details'),'button button-secondary');
        button.type='button'; button.setAttribute('aria-controls','run-history-detail');
        const expanded=!$('#run-history-detail').hidden&&state.runHistoryDetailId===run.fetch_id;
        button.setAttribute('aria-expanded',String(expanded));
        if(expanded)state.runHistoryDetailTrigger=button;
        button.addEventListener('click',()=>loadRunHistoryDetail(run.fetch_id,button)); actions.append(button);
      }
      else actions.textContent='—';
      if (run.recovery_available === true && typeof onResumeRecovery === 'function') {
        const resume = element('button', t('runs.recovery-resume'), 'button button-primary');
        resume.type = 'button';
        resume.addEventListener('click', async () => {
          resume.disabled = true;
          try { await onResumeRecovery(run); }
          finally { resume.disabled = false; }
        });
        actions.append(resume);
      }
      actions.dataset.label=headers[8];
      tr.append(actions); body.append(tr);
    });
    state.runHistoryOffset = data.next_offset ?? state.runHistoryOffset;
    state.runHistoryCursor = data.next_cursor || null;
    $('#run-history-more').hidden = data.next_cursor == null && data.next_offset == null;
    if (!data.items?.length && !append) root.append(element('p',t('runs.no-history')));
  } catch (error) { if (sequence === listSequence) root.replaceChildren(element('p',getErrorMessage(error,'runs.history-error'))); }
  finally { if(sequence===listSequence){root.removeAttribute('aria-busy');$('#run-history-loading').hidden=true;} }
}

function renderRunHistoryDetail(item, errorMessage = null) {
  const root=$('#run-history-detail');
  root.replaceChildren();
  const title=element('h2',t('runs.detail-title')); title.id='run-history-detail-title';
  const close=element('button',t('runs.close-detail'),'button button-secondary');
  close.type='button'; close.addEventListener('click',closeRunHistoryDetail);
  const heading=element('div',null,'panel-heading'); heading.append(title,close);
  root.setAttribute('aria-labelledby',title.id);
  root.append(heading);
  if(errorMessage){const message=element('p',errorMessage); message.setAttribute('role','alert'); root.append(message); return;}
  const list=element('dl','', 'detail-list detail-list--grid');
  const coverage=extractRunSourceCoverage(item);
  const sourceSummary=(item.source_manifest || []).map(source=>{
    const status=localizedStatus('fetch.source-status.',source.status || 'UNKNOWN');
    return `${localizedSourceName(source.source_id)}: ${status}`;
  }).join(' · ') || t('common.unavailable');
  const sourceCoverageSummary=coverage.sources.map(source=>{
    const sourceErrorKey = `fetch.source-error.${source.errorCode}`;
    const sourceError = source.errorCode
      ? (t(sourceErrorKey) === sourceErrorKey ? source.errorCode : t(sourceErrorKey)) : null;
    const counts=[
      source.providerReturnedRecords == null ? null : `${t('runs.provider-records')}: ${number(source.providerReturnedRecords)}`,
      source.retainedRecords == null ? null : `${t('runs.source-retained')}: ${number(source.retainedRecords)}`,
      source.rejectedRecords == null ? null : `${t('runs.source-rejected')}: ${number(source.rejectedRecords)}`,
      source.omittedRecords == null ? null : `${t('runs.source-omitted')}: ${number(source.omittedRecords)}`,
      source.providerRequestCount == null ? null : `${t('runs.source-provider-requests')}: ${number(source.providerRequestCount)}`,
      source.deliveryState ? `${t('runs.source-delivery')}: ${t(`fetch.delivery.${source.deliveryState}`)}` : null,
      source.cacheFreshness ? `${t('fetch.source-freshness', { state: t(`fetch.delivery.${source.cacheFreshness}`) })}` : null,
      source.sourceFetchedAt ? `${t('runs.source-observation-time')}: ${timestamp(source.sourceFetchedAt)}` : null,
      source.metric ? `${t('runs.metric')}: ${source.metric}${source.unit ? ` (${source.unit})` : ''}` : null,
      source.cacheDeliveryAt ? `${t('runs.cache-delivery-time')}: ${timestamp(source.cacheDeliveryAt)}` : null,
      source.nextEligibleAt ? `${t('runs.source-next-refresh')}: ${timestamp(source.nextEligibleAt)}` : null,
      sourceError ? `${t('runs.source-error')}: ${sourceError}` : null,
      source.failureDiagnostic ? `${t('runs.failure-diagnostic')}: ${[
        source.failureDiagnostic.failurePhase,
        source.failureDiagnostic.failureReason,
        source.failureDiagnostic.exceptionClass,
      ].filter(Boolean).join(' · ')}` : null,
      source.providerMethod ? `${t('runs.provider-method')}: ${source.providerMethod}` : null,
      source.query ? `${t('runs.source-query')}: ${source.query}` : null,
      source.queryScopes.length ? `${t('runs.source-scope')}: ${source.queryScopes.join(', ')}` : null,
      source.marketFilter ? `${t('runs.source-market')}: ${source.marketFilter}` : null,
      source.languageFilter ? `${t('runs.source-language')}: ${source.languageFilter}` : null,
      source.qualityFlags?.length ? `${t('runs.quality')}: ${source.qualityFlags.join(', ')}` : null,
    ].filter(Boolean).join(' · ');
    return `${localizedSourceName(source.sourceId)}: ${counts || t('common.unavailable')}`;
  }).join(' | ') || t('common.unavailable');
  const googleSummary=coverage.sources.filter(source=>source.sourceId==='google_trends_bulk').map(source=>{
    return [
      source.googleTopTermsCount==null?null:`${t('runs.google-top-terms')}: ${number(source.googleTopTermsCount)}`,
      source.googleRisingTermsCount==null?null:`${t('runs.google-rising-terms')}: ${number(source.googleRisingTermsCount)}`,
      source.googleSnapshotRefreshDate?`${t('runs.google-refresh-date')}: ${date(source.googleSnapshotRefreshDate)}`:null,
      source.googleObservationWeek?`${t('runs.google-observation-week')}: ${date(source.googleObservationWeek)}`:null,
      source.googleRSSKeywordCount==null?null:`${t('runs.google-rss-keywords')}: ${number(source.googleRSSKeywordCount)}`,
      source.googleRSSProviderDataAt?`${t('runs.google-source-time')}: ${timestamp(source.googleRSSProviderDataAt)}`:null,
      source.googleRSSFetchedAt?`${t('runs.google-fetched-at')}: ${timestamp(source.googleRSSFetchedAt)}`:null,
      source.googleProviderRequestCount==null?null:`${t('runs.source-provider-requests')}: ${number(source.googleProviderRequestCount)}`,
      source.deliveryState?`${t('runs.google-delivery')}: ${t(`fetch.delivery.${source.deliveryState}`)}`:null,
    ].filter(Boolean).join(' · ');
  }).filter(Boolean).join(' | ');
  const quality=(item.quality_flags || []).length
    ? t('runs.outcome.quality-notes',{count:number(item.quality_flags.length)})
    : t('runs.outcome.no-notes');
  const observationStart=item.observation_start ? date(item.observation_start) : null;
  const observationEnd=item.observation_end ? date(item.observation_end) : null;
  const observationWindow=observationStart&&observationEnd
    ? `${observationStart} – ${observationEnd}` : observationStart || observationEnd || t('common.unavailable');
  const processing=collectionProcessingEvidence(item);
  const values=[[t('runs.run-id'),item.fetch_id],[t('runs.status'),localizedStatus('status.',item.outcome_status || item.status)],
    [t('runs.mode'),localizedRunMode(item.data_mode)],[t('runs.sources'),sourceSummary],
    ...(processing ? [
      [t('runs.collection-processing'),localizedStatus('status.',processing.status),'wide'],
      ...(processing.stage && collectionStageLabel(processing.stage)
        ? [[t('runs.collection-phase'), collectionStageLabel(processing.stage), 'wide']] : []),
      ...(processing.errorCode ? [[t('runs.processing-error-code'),processing.errorCode,'wide']] : []),
    ] : []),
    ...(item.recovery_available === true
      ? [[t('runs.recovery'), t('runs.recovery-available'), 'wide']] : []),
    [t('runs.source-coverage'),sourceCoverageSummary,'wide'],
    ...(item.source_observations_status === 'OMITTED_WORKSPACE_LIMIT'
      ? [[t('runs.source-observation-detail-limit'), t('runs.source-observation-detail-limit-note'), 'wide']] : []),
    ...(googleSummary?[[t('runs.google-summary'),googleSummary,'wide']]:[]),
    [t('runs.provider-records'),coverage.providerRecordCount],
    [t('runs.observation-window'),observationWindow],
    [t('runs.received'),item.received_record_count ?? item.available],
    [t('runs.retained'),item.retained_record_count ?? item.processed],[t('runs.rejected'),item.rejected_record_count],
    [t('runs.outcome'),localizedRunOutcome(item)],[t('runs.quality'),quality],
    [t('runs.duration'),t('runs.duration-unavailable')],
    [t('runs.date'),item.run_at || item.updated_at || item.fetched_at ? timestamp(item.run_at || item.updated_at || item.fetched_at) : t('common.unavailable')]];
  for(const [label,value,width] of values){const row=element('div');if(width)row.className=width;row.append(element('dt',label),element('dd',typeof value==='number'?number(value):value == null?t('common.unavailable'):value));list.append(row);}
  root.append(list);
  const workspace = currentWorkspace();
  if (workspace && item.run_type === 'FETCH'
      && ['PROCESSING', 'SUBMITTING'].includes(String(item.status).toUpperCase())
      && typeof (item.fetch_id || item.id) === 'string') {
    const resume = element('button', t('runs.recovery-resume'), 'button button-primary');
    const resumeStatus = element('p', '', 'fine-print');
    resume.type = 'button';
    resume.addEventListener('click', async () => {
      resume.disabled = true;
      resumeStatus.textContent = t('common.loading');
      try {
        const runId = item.fetch_id || item.id;
        await resumeWorkspaceFetchIntoWorkspace(workspace.root, runId);
        await loadRunHistory();
        await loadRunHistoryDetail(runId, state.runHistoryDetailTrigger);
      } catch (error) {
        resumeStatus.textContent = getErrorMessage(error, 'runs.history-error');
      } finally { resume.disabled = false; }
    });
    root.append(resume, resumeStatus);
  }
}

function closeRunHistoryDetail() {
  const root=$('#run-history-detail');
  if (!root || root.hidden) return;
  state.runHistoryDetailSequence += 1;
  root.hidden=true;
  root.replaceChildren();
  root.removeAttribute('aria-labelledby');
  state.runHistoryDetailId=null;
  state.runHistoryDetailItem=null;
  const trigger=state.runHistoryDetailTrigger;
  state.runHistoryDetailTrigger=null;
  if(trigger?.isConnected){trigger.setAttribute('aria-expanded','false');trigger.focus();}
}

async function loadRunHistoryDetail(fetchId, trigger) {
  const root=$('#run-history-detail');
  if(state.runHistoryDetailTrigger&&state.runHistoryDetailTrigger!==trigger)state.runHistoryDetailTrigger.setAttribute('aria-expanded','false');
  state.runHistoryDetailTrigger=trigger || null;
  state.runHistoryDetailId=fetchId;
  if(trigger)trigger.setAttribute('aria-expanded','true');
  const sequence=++state.runHistoryDetailSequence;
  root.hidden=false;
  const title=element('h2',t('runs.detail-title')); title.id='run-history-detail-title';
  const loading=element('p',t('common.loading')); loading.setAttribute('role','status');
  root.replaceChildren(title,loading); root.setAttribute('aria-labelledby',title.id); root.focus();
  try {
    const workspace = currentWorkspace();
    const response = workspace
      ? { item: await readWorkspaceRunDetail(workspace.root, fetchId) }
      : await getJson('/api/v1/runs/history/'+encodeURIComponent(fetchId),{locale:getLocale()});
    if(sequence!==state.runHistoryDetailSequence||root.hidden)return;
    state.runHistoryDetailItem=response.item || {};
    renderRunHistoryDetail(state.runHistoryDetailItem);
  } catch(error) {
    if(sequence!==state.runHistoryDetailSequence||root.hidden)return;
    state.runHistoryDetailItem=null;
    renderRunHistoryDetail({},getErrorMessage(error,'runs.history-error'));
  }
}

  $('#run-history-refresh').addEventListener('click', () => loadRunHistory());
  $('#run-history-detail').addEventListener('keydown', (event) => { if (event.key === 'Escape') { event.preventDefault(); closeRunHistoryDetail(); } });
  $('#run-history-more').addEventListener('click', () => loadRunHistory({ append: true }));
  $('#run-history-search').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => loadRunHistory(), 250); });
  $('#run-history-status').addEventListener('change', () => loadRunHistory());
  return {
    load: loadRunHistory,
    relocalize() {
      if (window.location.pathname === '/runs') loadRunHistory();
      if (!$('#run-history-detail').hidden && state.runHistoryDetailItem) renderRunHistoryDetail(state.runHistoryDetailItem);
    },
  };
}

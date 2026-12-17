import { getJson, requestJson } from './api.js';
import { getLocale, t } from './i18n.js';
import { formatNumber, formatTimestamp } from './format.js';
import { currentWorkspace } from './workspace-manager.js';
import { queryWorkspaceRecords } from './workspace-storage.js';
import { saveWorkspaceProductRecommendation } from './workspace-products.js';

const $ = (selector) => document.querySelector(selector);
const PAGE_SIZE = 20;
const element = (tag, text = null, className = '') => {
  const node = document.createElement(tag);
  if (text !== null && text !== undefined) node.textContent = String(text);
  if (className) node.className = className;
  return node;
};
const number = (value) => formatNumber(value, getLocale());
const time = (value) => {
  const result = formatTimestamp(value, getLocale());
  return result === '—' ? t('common.unavailable') : result;
};

export function classifyEvidenceDataMode(evidenceScope) {
  if (!Array.isArray(evidenceScope) || evidenceScope.length === 0) return 'UNKNOWN';
  const modes = new Set();
  for (const item of evidenceScope) {
    if (!item || !['LIVE', 'SYNTHETIC'].includes(item.data_mode)) return 'UNKNOWN';
    modes.add(item.data_mode);
  }
  if (modes.size > 1) return 'MIXED';
  return modes.values().next().value;
}

export function isCurrentReportRequest(requestSequence, activeSequence, requestedWorkspaceId, activeWorkspaceId) {
  return requestSequence === activeSequence && requestedWorkspaceId === activeWorkspaceId;
}

export async function listWorkspaceRecommendationJobs(root, workspaceId, { limit = PAGE_SIZE, offset = 0 } = {}) {
  const items = [];
  let after_id = null;
  do {
    const records = await queryWorkspaceRecords(root, { type: 'ai_job', limit: 500, after_id });
    items.push(...records.items);
    if (items.length > 5000) throw new Error('WORKSPACE_QUERY_LIMIT');
    after_id = records.next_after_id;
  } while (after_id !== null);
  const jobs = items.filter(item => item.task === 'recommendations' && item.workspace_id === workspaceId)
    .sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
  return {
    items: jobs.slice(offset, offset + limit).map(item => ({
      job_id: item.id, created_at: item.created_at, status: item.status,
      result_available: Number.isInteger(item.recommendation_count),
      recommendation_count: item.recommendation_count, lineage: item.lineage || {},
    })),
    total: jobs.length,
    pointers: jobs,
  };
}

export function initializeReports() {
  const state = { items: [], offset: 0, total: 0, loading: false, sequence: 0,
    workspaceId: '', workspaceJobs: new Map(), details: new Map() };
  const list = $('#reports-list');
  const detail = $('#report-detail');
  const status = $('#reports-status');

  function renderList() {
    const query = ($('#reports-search')?.value || '').trim().toLocaleLowerCase();
    const visible = state.items.filter((item) => [item.job_id, item.status,
      item.lineage?.model_provider?.provider_name, item.lineage?.model_provider?.resolved_model]
      .filter(Boolean).join(' ').toLocaleLowerCase().includes(query));
    if (!visible.length) {
      list.replaceChildren(element('p', state.items.length ? t('reports.no-match') : t('reports.empty'), 'fine-print'));
    } else {
      list.replaceChildren(...visible.map((item) => {
        const card = element('article', null, 'panel report-entry');
        const heading = element('h2', item.job_id, 'mono');
        const meta = element('p', `${t('reports.created')}: ${time(item.created_at)} · ${
          t('reports.status-value', { value: item.status })} · ${t('reports.recommendations-count', {
          count: item.result_available
            ? number(item.recommendation_count ?? 0)
            : t('common.unavailable'),
        })}`, 'report-entry-meta');
        const provider = item.lineage?.model_provider;
        const attribution = provider?.provider_name
          ? element('p', `${provider.provider_name} · ${provider.resolved_model || provider.requested_model || t('common.unavailable')}`, 'fine-print')
          : element('p', t('reports.provider-unavailable'), 'fine-print');
        const open = element('button', t('reports.open'), 'button button-secondary');
        open.type = 'button';
        open.dataset.reportId = item.job_id;
        open.setAttribute('aria-controls', 'report-detail');
        card.append(heading, meta, attribution, open);
        return card;
      }));
    }
    $('#reports-more').hidden = state.offset >= state.total;
  }

  function addText(parent, label, value) {
    if (typeof value !== 'string' || !value.trim()) return;
    const section = element('section', null, 'report-field');
    section.append(element('h4', label), element('p', value));
    parent.append(section);
  }

  function addList(parent, label, values) {
    if (!Array.isArray(values) || !values.length) return;
    const section = element('section', null, 'report-field');
    section.append(element('h4', label));
    const ul = element('ul');
    const rows = values.filter((value) => typeof value === 'string' && value.trim());
    rows.slice(0, 5).forEach((value) => {
      if (typeof value === 'string' && value.trim()) ul.append(element('li', value));
    });
    if (ul.childElementCount) {
      section.append(ul);
      if (rows.length > 5) {
        const more = element('details');
        more.append(element('summary', t('ai.products.show-remaining-items', {
          count: rows.length - 5,
        })));
        const remaining = element('ul');
        rows.slice(5).forEach((value) => remaining.append(element('li', value)));
        more.append(remaining);
        section.append(more);
      }
      parent.append(section);
    }
  }

  function addOpportunityAssessment(parent, assessment) {
    if (!assessment || typeof assessment !== 'object') return;
    const section = element('section', null, 'report-field');
    section.append(element('h3', t('reports.assessment-title')));
    const trend = assessment.trend_attention || {};
    addText(section, t('reports.trend-attention'), [trend.status, trend.interpretation]
      .filter((value) => typeof value === 'string' && value).join(' · '));
    addList(section, t('reports.trend-sources'), [
      ...(Array.isArray(trend.source_ids) ? trend.source_ids : []),
      ...(Array.isArray(trend.evidence_roles) ? trend.evidence_roles : []),
    ]);
    addList(section, t('reports.trend-results'), (trend.evidence || []).map((signal) => [
      signal.source_id, signal.direction, signal.metric,
      signal.value === undefined ? null : `${signal.value}${signal.unit ? ` ${signal.unit}` : ''}`,
      signal.observation_date,
    ].filter(Boolean).join(' · ')));
    addText(section, t('reports.physical-relevance'), assessment.physical_product_relevance?.hypothesis);
    addText(section, t('reports.use-case-hypothesis'), assessment.consumer_use_case_hypothesis);
    addText(section, t('reports.commercial-hypothesis'), assessment.commercial_opportunity_hypothesis);
    addList(section, t('reports.manufacturing-hypothesis'), assessment.manufacturing_feasibility_hypothesis);
    addList(section, t('reports.export-hypothesis'), assessment.export_potential_hypothesis);
    addText(section, t('reports.evidence-strength'), assessment.evidence_strength?.label);
    addList(section, t('reports.ip-trademark-risks'), assessment.ip_trademark_risks);
    if (section.childElementCount > 1) parent.append(section);
  }

  function renderDetail(job, error = null) {
    detail.hidden = false;
    const title = element('h2', t('reports.detail-title'));
    const identity = element('p', job.job_id || t('common.unavailable'), 'mono fine-print');
    const stateLine = element('p', `${t('reports.status-value', { value: job.status || t('common.unavailable') })} · ${
      t('reports.progress', { processed: number(job.processed || 0), total: number(job.progress?.total || 0) })}`, 'fine-print');
    const close = element('button', t('reports.close'), 'button button-secondary');
    close.type = 'button';
    close.addEventListener('click', () => {
      detail.hidden = true;
      detail.replaceChildren();
      const url = new URL(window.location.href);
      url.searchParams.delete('job_id');
      window.history.replaceState(null, '', url);
      $('#reports-search')?.focus();
    });
    detail.replaceChildren(title, identity, stateLine, close);
    if (error) {
      detail.append(element('p', error, 'notice notice--warning'));
      return;
    }
    const model = job.lineage?.model_provider || {};
    const attribution = [model.provider_name, model.resolved_model || model.requested_model,
      model.generation_id ? `${t('reports.generation')}: ${model.generation_id}` : null]
      .filter(Boolean).join(' · ');
    addText(detail, t('reports.provider'), attribution || t('reports.provider-unavailable'));
    const lineage = job.lineage || {};
    const workspaceJob = state.workspaceJobs.get(job.job_id);
    const evidenceScope = Array.isArray(job.report_result?.evidence_scope)
      ? job.report_result.evidence_scope : workspaceJob?.evidence_scope;
    const dataMode = classifyEvidenceDataMode(evidenceScope);
    detail.append(element('p', `${t('reports.data-mode-label')}: ${t(`reports.data-mode-${dataMode.toLocaleLowerCase()}`)}`,
      'notice notice--info'));
    const validation = job.validation_diagnostics || workspaceJob?.validation_diagnostics;
    if (validation && typeof validation === 'object') {
      const diagnostic = [validation.reason_code, validation.field_path, validation.expected_constraint]
        .filter(value => typeof value === 'string' && value).join(' · ');
      addText(detail, t('reports.validation-diagnostics'), diagnostic);
    }
    addText(detail, t('reports.prompt-version'), lineage.prompt_version || '');
    addText(detail, t('reports.policy-version'), lineage.transfer_policy_version || lineage.policy_version || '');
    if (job.result_expires_at) addText(detail, t('reports.expires'), time(job.result_expires_at));

    if (Array.isArray(job.report_result?.candidate_assessments)
        && job.report_result.candidate_assessments.length) {
      const screened = element('section', null, 'report-field');
      screened.append(element('h3', t('reports.candidate-screen')));
      const list = element('ul');
      job.report_result.candidate_assessments.forEach((candidate) => {
        if (!candidate || typeof candidate !== 'object') return;
        list.append(element('li', t('reports.candidate-status', {
          keyword_id: candidate.keyword_id || t('common.unavailable'),
          status: candidate.status || t('common.unavailable'),
          reason: candidate.reason_code || t('common.unavailable'),
        }) + (Array.isArray(candidate.ip_trademark_risks) && candidate.ip_trademark_risks.length
          ? ` · ${t('reports.candidate-ip-risk', { risk: candidate.ip_trademark_risks.join('; ') })}` : '')
          + (candidate.opportunity_type
            ? ` · ${t('reports.opportunity-type')}: ${candidate.opportunity_type}`
              + (candidate.indirect_opportunity_type
                ? ` (${candidate.indirect_opportunity_type})` : '') : '')
          + (candidate.product_analysis_eligible === true
            ? ` · ${t('reports.analysis-eligible')}`
            : ` · ${t('reports.analysis-blocked', {
              reason: candidate.analysis_reason_code || t('common.unavailable'),
            })}`)));
      });
      screened.append(list);
      detail.append(screened);
    }
    const evidenceLineage = (evidenceScope || []).flatMap((item) =>
      (item.evidence_context || []).map((reference) =>
        `${item.keyword_id} · ${reference.source_id} · ${reference.metric || t('common.unavailable')}`
          + ` ${reference.unit || ''} · ${reference.evidence_id}`));
    addList(detail, t('reports.evidence-lineage'), [...new Set(evidenceLineage)]);

    const recommendations = job.report_result?.recommendations;
    if (!Array.isArray(recommendations)) {
      const message = job.status === 'INVALID_OUTPUT'
        ? t('reports.invalid-output-no-result') : t('reports.result-expired');
      detail.append(element('p', message, 'notice notice--info'));
      return;
    }
    if (!recommendations.length) {
      detail.append(element('p', t('reports.no-recommendations'), 'notice notice--info'));
      return;
    }
    recommendations.forEach((recommendation, index) => {
      const card = element('article', null, 'report-recommendation');
      card.append(element('p', t('reports.hypothesis-caveat'), 'notice notice--warning'));
      card.append(element('h3', recommendation.product_name));
      addText(card, t('reports.category'), recommendation.product_category);
      addText(card, t('reports.why'), recommendation.why_this_product);
      addText(card, t('reports.consumer-segment'), recommendation.consumer_segment);
      addText(card, t('reports.seasonality'), recommendation.seasonality);
      addOpportunityAssessment(card, recommendation.opportunity_assessment);
      addList(card, t('reports.materials'), recommendation.possible_materials);
      addList(card, t('reports.manufacturing'), recommendation.manufacturing_considerations);
      addList(card, t('reports.export'), recommendation.export_considerations);
      addList(card, t('reports.competition'), recommendation.competition_risks);
      addList(card, t('reports.ip'), recommendation.ip_risks);
      addList(card, t('reports.regulatory'), recommendation.regulatory_risks);
      addText(card, t('reports.uncertainty'), recommendation.uncertainty);
      addList(card, t('reports.research-steps'), recommendation.research_steps);
      addList(card, t('reports.related-keywords'), recommendation.related_keyword_ids);
      addList(card, t('reports.evidence-ids'), recommendation.supporting_evidence_ids);
      const save = element('button', t('reports.save-product'), 'button button-primary');
      save.type = 'button';
      save.dataset.saveReportJob = job.job_id;
      save.dataset.recommendationIndex = String(index);
      card.append(save);
      detail.append(card);
    });
  }

  async function openReport(jobId) {
    if (!jobId) return;
    const requestSequence = state.sequence;
    const requestWorkspaceId = currentWorkspace()?.workspace_id || '';
    const url = new URL(window.location.href);
    url.searchParams.set('job_id', jobId);
    window.history.replaceState(null, '', url);
    detail.hidden = false;
    detail.replaceChildren(element('p', t('common.loading'), 'fine-print'));
    try {
      const workspace = currentWorkspace();
      if (workspace) {
        const pointer = state.workspaceJobs.get(jobId);
        if (!pointer || pointer.workspace_id !== workspace.workspace_id
            || state.workspaceId !== workspace.workspace_id) {
          throw new Error(t('reports.load-error'));
        }
      }
      const job = await getJson(`/api/v1/ai/jobs/${encodeURIComponent(jobId)}`, { locale: getLocale() });
      const activeWorkspaceId = currentWorkspace()?.workspace_id || '';
      if (!isCurrentReportRequest(requestSequence, state.sequence, requestWorkspaceId, activeWorkspaceId)) return;
      state.details.set(jobId, job);
      renderDetail(job);
    } catch (error) {
      const activeWorkspaceId = currentWorkspace()?.workspace_id || '';
      if (!isCurrentReportRequest(requestSequence, state.sequence, requestWorkspaceId, activeWorkspaceId)) return;
      renderDetail({ job_id: jobId }, error?.message || t('reports.load-error'));
    }
    detail.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }

  async function load({ append = false } = {}) {
    if (state.loading) return;
    state.loading = true;
    const sequence = ++state.sequence;
    status.textContent = t('common.loading');
    if (!append) {
      state.items = [];
      state.offset = 0;
      state.total = 0;
    }
    try {
      const workspace = currentWorkspace();
      let page;
      let trendSummary = null;
      if (workspace) {
        if (append && state.workspaceId !== workspace.workspace_id) {
          state.items = [];
          state.offset = 0;
          state.total = 0;
          append = false;
        }
        if (!append) {
          const workspacePage = await listWorkspaceRecommendationJobs(
            workspace.root, workspace.workspace_id, { limit: PAGE_SIZE, offset: 0 });
          const trendStatuses = [];
          let afterStatusId = null;
          do {
            const result = await queryWorkspaceRecords(workspace.root, { type: 'trend_analysis_status', limit: 500, after_id: afterStatusId });
            trendStatuses.push(...result.items);
            afterStatusId = result.next_after_id;
          } while (afterStatusId !== null && trendStatuses.length <= 5000);
          if (trendStatuses.length) trendSummary = {
            scope: trendStatuses.length,
            completed: trendStatuses.filter(item => item.status === 'COMPLETED').length,
            insufficient: trendStatuses.filter(item => ['INSUFFICIENT_EVIDENCE', 'INSUFFICIENT_DATA', 'INSUFFICIENT_BASELINE'].includes(item.status)).length,
            pending: trendStatuses.filter(item => item.status === 'PENDING').length,
            failed: trendStatuses.filter(item => item.status === 'FAILED').length,
          };
          state.workspaceId = workspace.workspace_id;
          state.workspaceJobs = new Map(workspacePage.pointers.map(item => [item.id, item]));
          page = workspacePage;
        } else {
          page = await listWorkspaceRecommendationJobs(workspace.root, workspace.workspace_id,
            { limit: PAGE_SIZE, offset: state.offset });
          state.workspaceJobs = new Map([...state.workspaceJobs, ...page.pointers.map(item => [item.id, item])]);
        }
      } else {
        state.workspaceId = '';
        state.workspaceJobs.clear();
        page = await getJson(`/api/v1/ai/jobs?task=recommendations&limit=${PAGE_SIZE}&offset=${state.offset}`, {
          locale: getLocale(),
        });
      }
      if (sequence !== state.sequence) return;
      state.items = append ? [...state.items, ...(page.items || [])] : (page.items || []);
      state.offset = state.items.length;
      state.total = page.total || 0;
      status.textContent = [t('reports.count', { count: number(state.total) }), trendSummary
        ? `${getLocale() === 'vi' ? 'Phân tích xu hướng' : 'Trend analysis'}: ${trendSummary.scope} · ${getLocale() === 'vi' ? 'hoàn tất' : 'completed'} ${trendSummary.completed} · ${getLocale() === 'vi' ? 'thiếu evidence' : 'insufficient'} ${trendSummary.insufficient} · ${getLocale() === 'vi' ? 'đang chờ' : 'pending'} ${trendSummary.pending} · ${getLocale() === 'vi' ? 'lỗi' : 'failed'} ${trendSummary.failed}` : ''].filter(Boolean).join(' · ');
      renderList();
      const jobId = new URLSearchParams(window.location.search).get('job_id');
      if (jobId) await openReport(jobId);
    } catch (error) {
      if (sequence !== state.sequence) return;
      status.textContent = error?.message || t('reports.load-error');
      if (!append) list.replaceChildren();
      $('#reports-more').hidden = true;
    } finally {
      if (sequence === state.sequence) state.loading = false;
    }
  }

  $('#reports-refresh').addEventListener('click', () => { detail.hidden = true; void load(); });
  document.addEventListener('trendscout:workspace', () => {
    state.sequence += 1;
    state.loading = false;
    state.items = [];
    state.offset = 0;
    state.total = 0;
    state.workspaceId = '';
    state.workspaceJobs.clear();
    state.details.clear();
    detail.hidden = true;
    const url = new URL(window.location.href);
    url.searchParams.delete('job_id');
    window.history.replaceState(null, '', url);
    if (window.location.pathname === '/reports') void load();
  });
  $('#reports-search').addEventListener('input', renderList);
  $('#reports-more').addEventListener('click', () => void load({ append: true }));
  list.addEventListener('click', (event) => {
    const button = event.target.closest('[data-report-id]');
    if (button) void openReport(button.dataset.reportId);
  });
  detail.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-save-report-job]');
    if (!button) return;
    button.disabled = true;
    try {
      const jobId = button.dataset.saveReportJob;
      const recommendationIndex = Number(button.dataset.recommendationIndex);
      const workspace = currentWorkspace();
      let saved;
      if (workspace) {
        const pointer = state.workspaceJobs.get(jobId);
        const job = state.details.get(jobId);
        const recommendation = job?.report_result?.recommendations?.[recommendationIndex];
        if (!pointer || pointer.workspace_id !== workspace.workspace_id
            || state.workspaceId !== workspace.workspace_id || !recommendation) {
          throw new Error(t('reports.save-error'));
        }
        saved = await saveWorkspaceProductRecommendation(workspace.root, {
          recommendation, lineage: job.lineage || {}, source_job_id: jobId,
          recommendation_index: recommendationIndex,
        });
      } else {
        saved = await requestJson('/api/v1/ai/product-ideas', {
          method: 'POST', locale: getLocale(),
          body: { job_id: jobId, recommendation_index: recommendationIndex },
        });
      }
      const link = element('a', t('reports.saved-product'), 'button button-secondary');
      link.href = `/products?idea_id=${encodeURIComponent(saved.id)}`;
      button.replaceWith(link);
    } catch (error) {
      button.disabled = false;
      status.textContent = error?.message || t('reports.save-error');
    }
  });

  return {
    load,
    relocalize() {
      status.textContent = t('reports.count', { count: number(state.total) });
      renderList();
      const jobId = new URLSearchParams(window.location.search).get('job_id');
      if (window.location.pathname === '/reports' && jobId) void openReport(jobId);
    },
  };
}

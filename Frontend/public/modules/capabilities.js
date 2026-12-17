import { getJson } from './api.js';
import { createSourceMark } from './source-brand.js';

const CAPABILITIES_REQUEST_TIMEOUT_MS = 55_000;
const CAPABILITY_RETRY_DELAYS_MS = Object.freeze([2_000, 5_000, 10_000]);
const CAPABILITIES_CACHE_KEY = 'trendscout.public-capabilities.v1';
const ACTIVE_FETCH_SOURCE_IDS = new Set([
  'wikimedia_pageviews_top_per_country',
  'google_trends_bulk',
]);
const MANUAL_IMPORT_SOURCE_IDS = new Set(['google_trends_youtube_search']);

function storageOrNull(storage) {
  if (storage !== undefined) return storage;
  try { return globalThis.localStorage; } catch { return null; }
}

function validCapabilities(value) {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value)
    && Array.isArray(value.sources));
}

export function readLastKnownCapabilities(storage) {
  try {
    const store = storageOrNull(storage);
    const value = JSON.parse(store?.getItem(CAPABILITIES_CACHE_KEY) || 'null');
    if (value?.schema !== 1 || !validCapabilities(value.capabilities)
        || typeof value.checkedAt !== 'string'
        || !Number.isFinite(Date.parse(value.checkedAt))) return null;
    return { capabilities: value.capabilities, checkedAt: value.checkedAt };
  } catch {
    return null;
  }
}

export function saveLastKnownCapabilities(capabilities, storage) {
  if (!validCapabilities(capabilities)) return false;
  try {
    const store = storageOrNull(storage);
    if (!store) return false;
    store.setItem(CAPABILITIES_CACHE_KEY, JSON.stringify({
      schema: 1,
      checkedAt: new Date().toISOString(),
      capabilities,
    }));
    return true;
  } catch {
    return false;
  }
}

export function capabilityRetryDelayMs(attempt) {
  return Number.isInteger(attempt) && attempt >= 0
    ? CAPABILITY_RETRY_DELAYS_MS[attempt] ?? null
    : null;
}

export function isRetryableCapabilityCheckError(error) {
  const status = error?.status;
  return !Number.isInteger(status) || status === 429 || status >= 500;
}

// Translate only exact known registry text; changed provider metadata remains visible as supplied.
const SOURCE_TEXT = {
  "wikimedia_pageviews_top_per_country": {
    "meaning": "Approximate upper-bound pageviews for listed pages",
    "scope": "US country-scoped Wikimedia top list"
  },
  "google_trends_bulk": {
    "meaning": "Google Trends relative search interest",
    "scope": "US DMA snapshot; not search volume or purchase intent"
  }
};

const STATUS_FIELDS = [
  ['sources.adapter', 'adapter_status'],
  ['sources.configuration', 'configuration_status'],
  ['sources.approval', 'approval_status'],
  ['sources.local-verification', 'local_live_verification_status'],
  ['sources.current-operation', 'enabled_for_current_operation'],
  ['sources.operational-readiness', 'operational_readiness'],
  ['sources.provider-quota-status', 'provider_quota_status'],
  ['sources.latest-fetch', null],
  ['sources.production-readiness', 'production_readiness'],
];
const FETCH_DEFAULTS_KEY = 'trendscout.fetch-default-sources.v1';
let sourceDescriptors = new Map();
let sourceCapabilitiesStale = false;

export function sourceCapabilityDisplay(enabled, stale) {
  if (stale) {
    return {
      groupKey: enabled ? 'sources.last-known-ready' : 'sources.last-known-locked',
      statusKey: enabled ? 'sources.status-last-known-ready' : 'sources.status-last-known-locked',
      badgeKey: enabled ? 'source.last-known-enabled' : 'source.last-known-disabled',
      active: false,
    };
  }
  return {
    groupKey: enabled ? 'sources.ready' : 'sources.locked',
    statusKey: enabled ? 'sources.status-ready' : 'sources.status-locked',
    badgeKey: enabled ? 'source.enabled' : 'source.disabled',
    active: enabled,
  };
}

function currentOrLastKnownStatus(status, stale, translate) {
  const value = localizedStatus(status, translate);
  return stale ? translate('sources.last-known-state', { status: value }) : value;
}

function enabledSourceIds(capabilities) {
  return (Array.isArray(capabilities?.sources) ? capabilities.sources : [])
    .filter((source) => ACTIVE_FETCH_SOURCE_IDS.has(source?.source_id))
    .filter((source) => source?.enabled_for_current_operation === true)
    .map((source) => source.source_id)
    .filter((sourceId) => typeof sourceId === 'string');
}

export function sourceAvailableForOperation(source) {
  if (!ACTIVE_FETCH_SOURCE_IDS.has(source?.source_id)
      || source?.enabled_for_current_operation !== true
      || source?.operational_readiness === 'BLOCKED') return false;
  return true;
}

export function enabledFetchSourceIds(capabilities) {
  const sources = new Map((Array.isArray(capabilities?.sources) ? capabilities.sources : [])
    .map((source) => [source?.source_id, source]));
  return enabledSourceIds(capabilities).filter((sourceId) => {
    const source = sources.get(sourceId);
    return sourceAvailableForOperation(source);
  });
}

function readFetchDefaults() {
  try {
    const parsed = JSON.parse(localStorage.getItem(FETCH_DEFAULTS_KEY) || 'null');
    return Array.isArray(parsed) && parsed.every((item) => typeof item === 'string')
      ? [...new Set(parsed)] : null;
  } catch {
    return null;
  }
}

export function defaultFetchSourceIds(capabilities) {
  const enabled = enabledFetchSourceIds(capabilities);
  const saved = readFetchDefaults();
  if (!saved) return null;
  const selected = saved.filter((sourceId) => enabled.includes(sourceId));
  return selected.length ? selected : null;
}

export function initialFetchDefaultSourceIds(capabilities) {
  return enabledFetchSourceIds(capabilities);
}

export function renderFetchDefaults(capabilities, translate) {
  const fieldset = document.querySelector('#fetch-default-sources');
  const status = document.querySelector('#fetch-default-status');
  if (!fieldset) return;
  const saved = readFetchDefaults();
  const enabled = enabledFetchSourceIds(capabilities);
  const initial = saved ? saved.filter((sourceId) => enabled.includes(sourceId))
    : initialFetchDefaultSourceIds(capabilities);
  const selected = new Set(initial);
  const labels = {
    wikimedia_pageviews_top_per_country: 'fetch.source.wikimedia',
    google_trends_bulk: 'fetch.source.google',
  };
  fieldset.replaceChildren();
  for (const source of Array.isArray(capabilities?.sources) ? capabilities.sources : []) {
    const sourceId = source?.source_id;
    if (typeof sourceId !== 'string') continue;
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = sourceId;
    input.checked = selected.has(sourceId);
    input.disabled = !enabled.includes(sourceId);
    const label = document.createElement('label');
    const nameKey = labels[sourceId];
    label.append(input, document.createTextNode(' ' + (nameKey ? translate(nameKey) : source.display_name || sourceId)));
    fieldset.append(label);
  }
  fieldset.onchange = () => {
    const values = [...fieldset.querySelectorAll('input[type="checkbox"]:checked')]
      .map((input) => input.value);
    if (!values.length) {
      fieldset.querySelector('input[type="checkbox"]:enabled')?.click();
      if (status) status.textContent = translate('sources.fetch-defaults-required');
      return;
    }
    try {
      localStorage.setItem(FETCH_DEFAULTS_KEY, JSON.stringify(values));
      if (status) status.textContent = translate('sources.fetch-defaults-saved');
    } catch {
      if (status) status.textContent = translate('sources.fetch-defaults-storage-error');
    }
  };
  if (status) status.textContent = saved
    ? translate('sources.fetch-defaults-saved') : translate('sources.fetch-defaults-all');
}

export function loadCapabilities(locale = 'vi') {
  return getJson('/api/v1/capabilities', {
    locale,
    timeoutMs: CAPABILITIES_REQUEST_TIMEOUT_MS,
  });
}

export function isLocalLiveDemo(capabilities) {
  return capabilities?.data_mode === 'LIVE' && capabilities.local_live_demo === true
    && capabilities.environment_mode === 'local' && capabilities.read_only === false;
}

export function isVercelSharedLive(capabilities) {
  return capabilities?.data_mode === 'LIVE' && capabilities.vercel_shared_live === true
    && capabilities.environment_mode === 'vercel' && capabilities.read_only === false;
}

export function cacheOnlySourceIds(capabilities) {
  if (!Array.isArray(capabilities?.cache_only_source_ids)) return [];
  const knownSources = new Set((Array.isArray(capabilities.sources) ? capabilities.sources : [])
    .map((source) => source?.source_id)
    .filter((sourceId) => ACTIVE_FETCH_SOURCE_IDS.has(sourceId)));
  return [...new Set(capabilities.cache_only_source_ids.filter((sourceId) =>
    typeof sourceId === 'string' && knownSources.has(sourceId)))];
}

export function canStartCacheOnly(capabilities) {
  return capabilities?.cache_only_enabled === true
    && capabilities.authentication_required === false
    && (isVercelSharedLive(capabilities) || isLocalLiveDemo(capabilities))
    && cacheOnlySourceIds(capabilities).length > 0;
}

export function canStartFetch(capabilities) {
  return capabilities?.public_fetch_enabled === true && capabilities.fetch_enabled === true
    && capabilities.authentication_required === false
    && (capabilities.data_mode === 'SYNTHETIC' || isLocalLiveDemo(capabilities)
      || isVercelSharedLive(capabilities))
    && Array.isArray(capabilities.sources)
    && enabledFetchSourceIds(capabilities).length > 0;
}

export function acceptsDiscovery(capabilities, discovery) {
  return (capabilities?.data_mode === 'SYNTHETIC' && discovery?.data_mode === 'SYNTHETIC')
    || ((isLocalLiveDemo(capabilities) || isVercelSharedLive(capabilities))
      && ['LIVE', 'MIXED'].includes(discovery?.data_mode));
}

export function localizedStatus(value, translate) {
  if (value === true) return translate('common.enabled');
  if (value === false) return translate('common.disabled');
  if (typeof value !== 'string' || !value) return translate('source.status-unknown');
  const sourceStatus = 'source.status.' + value.toLowerCase();
  const localizedSourceStatus = translate(sourceStatus);
  if (localizedSourceStatus !== sourceStatus) return localizedSourceStatus;
  const fetchStatus = 'fetch.source-status.' + value.toUpperCase();
  const localizedFetchStatus = translate(fetchStatus);
  return localizedFetchStatus === fetchStatus ? localizedSourceStatus : localizedFetchStatus;
}

function localizedSourceText(descriptor, field, value, translate) {
  if(!value)return '—';
  if(SOURCE_TEXT[descriptor.source_id]?.[field]!==value)return value;
  const key=`phoenix.source.${descriptor.source_id}.${field}`;
  const translated=translate(key);
  return translated===key?value:translated;
}

function localizedMetric(value, kind, translate) {
  if(!value)return '—';
  const key=`algorithms.${kind}.${String(value).toLowerCase().replaceAll(' ','_')}`;
  const translated=translate(key);
  return translated===key?value:translated;
}

function capabilityRow(list, label, value) {
  const dt=document.createElement('dt');dt.textContent=label;
  const dd=document.createElement('dd');dd.textContent=value;
  const row=document.createElement('div');row.append(dt,dd);list.append(row);
}

function savedFetchSummary(activity, translate) {
  if (!activity) return translate('source.fetch-no-saved-data');
  const status = ['SUCCESS', 'PARTIAL', 'FAILED'].includes(activity.status)
    ? translate(`source.fetch.${activity.status.toLowerCase()}`)
    : translate('source.status-unknown');
  const count = Number.isInteger(activity.record_count) && activity.record_count >= 0
    ? `${new Intl.NumberFormat(document.documentElement.lang || 'vi').format(activity.record_count)} ${translate('source.fetch-records')}`
    : translate('source.fetch-count-unavailable');
  const fetched = activity.fetched_at ? new Date(activity.fetched_at) : null;
  const date = fetched && !Number.isNaN(fetched.getTime())
    ? new Intl.DateTimeFormat(document.documentElement.lang || 'vi', {dateStyle:'medium',timeStyle:'short'}).format(fetched)
    : translate('source.fetch-time-unavailable');
  return `${status} · ${count} · ${date}`;
}

export function workspaceSourceFetch(workspaceSummary, sourceId) {
  const runs = Array.isArray(workspaceSummary?.fetch_runs) ? workspaceSummary.fetch_runs : [];
  const ordered = [...runs].sort((left, right) => {
    const leftAt = Date.parse(left?.completed_at || left?.run_at || left?.started_at || '') || 0;
    const rightAt = Date.parse(right?.completed_at || right?.run_at || right?.started_at || '') || 0;
    return rightAt - leftAt;
  });
  for (const run of ordered) {
    const source = Array.isArray(run?.source_manifest)
      ? run.source_manifest.find((item) => item?.source_id === sourceId) : null;
    if (!source) continue;
    const coverage = source.coverage && typeof source.coverage === 'object' ? source.coverage : {};
    const providers = coverage.providers && typeof coverage.providers === 'object'
      ? coverage.providers : {};
    const rss = providers.google_trends_rss || {};
    const bigquery = providers.google_bigquery || {};
    const cachedDelivery = coverage.cache_freshness === 'CACHED'
      || (coverage.provider_request_count === 0 && Boolean(coverage.cache_delivery_at));
    const deliveryState = cachedDelivery ? 'CACHED'
      : Number.isInteger(coverage.provider_request_count) && coverage.provider_request_count > 0
        ? 'FRESH' : 'UNKNOWN';
    const fetchedAt = rss.fetched_at || bigquery.fetched_at || coverage.cache_delivery_at
      || run.completed_at || run.run_at || run.started_at || null;
    const status = typeof source.status === 'string' ? source.status.toUpperCase()
      : typeof run.outcome_status === 'string' ? run.outcome_status.toUpperCase() : null;
    const result = {
      status,
      record_count: Number.isInteger(source.record_count) ? source.record_count : null,
      fetched_at: fetchedAt,
      delivery_state: deliveryState,
      data_mode: run.data_mode || run.mode || null,
    };
    if (sourceId === 'google_trends_bulk') {
      result.google_coverage = {
        refresh_date: bigquery.refresh_date || null,
        observation_week: bigquery.observation_week || null,
        query_rows_received: Number.isInteger(bigquery.query_rows_received)
          ? bigquery.query_rows_received : null,
        bytes_processed: Number.isInteger(bigquery.bytes_processed)
          ? bigquery.bytes_processed : null,
        cache_hit: typeof bigquery.cache_hit === 'boolean' ? bigquery.cache_hit : null,
        rss_status: rss.status || 'NOT_REQUESTED',
        rss_provider_data_at: rss.provider_data_at || null,
        rss_provider_request_count: Number.isInteger(rss.provider_request_count)
          ? rss.provider_request_count : null,
        delivery_state: deliveryState,
      };
    }
    return result;
  }
  return null;
}

function scheduleTimestamp(value, timezone) {
  const timestamp = typeof value === 'string' ? new Date(value) : null;
  return timestamp && !Number.isNaN(timestamp.getTime())
    ? new Intl.DateTimeFormat(document.documentElement.lang || 'vi', {
      dateStyle: 'medium', timeStyle: 'short', timeZone: timezone,
    }).format(timestamp)
    : null;
}

export function renderSourceCapabilities(capabilities, translate, { stale = false, workspaceSummary = null } = {}) {
  sourceCapabilitiesStale = stale === true;
  const allSources = [
    ...(Array.isArray(capabilities?.sources) ? capabilities.sources : []),
    ...(Array.isArray(capabilities?.manual_import_sources)
      ? capabilities.manual_import_sources : []),
  ];
  const descriptors = new Map(allSources
    .filter((source) => ACTIVE_FETCH_SOURCE_IDS.has(source?.source_id)
      || MANUAL_IMPORT_SOURCE_IDS.has(source?.source_id))
    .map((source) => [source.source_id, source]));
  const readySourceIds = new Set(enabledFetchSourceIds(capabilities));
  sourceDescriptors = descriptors;
  const grid = document.querySelector('#source-registry-list');
  const readyList = document.querySelector('#source-ready-list');
  const lockedList = document.querySelector('#source-locked-list');
  const readyHeading = document.querySelector('#source-ready-title');
  const lockedHeading = document.querySelector('#source-locked-title');
  if (readyHeading) readyHeading.textContent = translate(sourceCapabilityDisplay(true, stale).groupKey);
  if (lockedHeading) lockedHeading.textContent = translate(sourceCapabilityDisplay(false, stale).groupKey);
  const state = document.querySelector('#source-registry-state');
  if (state) {
    state.hidden = Boolean(capabilities && Array.isArray(capabilities.sources) && descriptors.size);
    state.textContent = translate(!capabilities || !Array.isArray(capabilities.sources) ? 'phoenix.source-load-error' : 'phoenix.source-empty');
  }
  const retry = document.querySelector('#source-capabilities-retry');
  if (retry) retry.hidden = Boolean(capabilities && Array.isArray(capabilities.sources));
  if (grid) {
    grid.replaceChildren();
    readyList?.replaceChildren();
    lockedList?.replaceChildren();
    for (const descriptor of descriptors.values()) {
      const savedFetch = workspaceSourceFetch(workspaceSummary, descriptor.source_id)
        || descriptor.last_saved_fetch || null;
      const card=document.createElement('article'); card.className='panel source-card';
      card.dataset.sourceId = descriptor.source_id;
      const head=document.createElement('div'); head.className='source-card-head';
      const icon=createSourceMark(descriptor.source_id); icon.classList.add('source-monogram');
      const badge=document.createElement('span'); badge.className='pill pill--gray';
      const badges=document.createElement('div'); badges.className='source-card-badges';
      const adapterBadge=document.createElement('span'); adapterBadge.className='source-adapter-badge';
      const statusBadge = descriptor.local_live_verification_status === 'LOCAL_LIVE_VERIFIED'
        ? descriptor.local_live_verification_status : descriptor.adapter_status;
      const localizedAdapterStatus = localizedStatus(statusBadge,translate);
      adapterBadge.textContent = stale
        ? translate('sources.last-known-state', { status: localizedAdapterStatus })
        : localizedAdapterStatus;
      badges.append(adapterBadge,badge); head.append(icon,badges); card.append(head);
      const title=document.createElement('h2');
      const titleLink=document.createElement('a');
      titleLink.textContent=descriptor.display_name || descriptor.source_id;
      titleLink.href=`/sources/${encodeURIComponent(descriptor.source_id)}`;
      titleLink.setAttribute('aria-label', translate('sources.open-details', {
        name: descriptor.display_name || descriptor.source_id,
      }));
      titleLink.dataset.sourceDetailRoute='true';
      title.append(titleLink); card.append(title);
      const summary=document.createElement('p'); summary.textContent=localizedSourceText(descriptor,'meaning',descriptor.metric?.meaning,translate); card.append(summary);
      const list=document.createElement('dl'); list.className='detail-list';
      for (const [labelKey,field] of STATUS_FIELDS) {
        const label=document.createElement('dt'); label.textContent=translate(labelKey);
        const value=document.createElement('dd');
        const status = field === null ? null : currentOrLastKnownStatus(descriptor[field], stale, translate);
        value.textContent = field === null ? savedFetchSummary(savedFetch,translate)
          : status;
        const row=document.createElement('div'); row.append(label,value); list.append(row);
      }
      if (descriptor.source_id === 'wikimedia_pageviews_top_per_country') {
        const saved = savedFetch || {};
        const delivered = ['SUCCESS', 'PARTIAL'].includes(saved.status)
          ? saved.delivery_state : null;
        capabilityRow(list, translate('source.latest-delivery'),
          delivered ? translate(`fetch.delivery.${delivered}`) : translate('common.unavailable'));
      }
      if (descriptor.source_id === 'google_trends_bulk') {
        const workflow = capabilities?.google_workflow || {};
        capabilityRow(list, translate('source.google-trends-discovery'), localizedStatus(workflow.trends_discovery, translate));
        capabilityRow(list, translate('source.google-rss-discovery'), localizedStatus(workflow.rss_discovery, translate));
        const saved = savedFetch?.google_coverage;
        if (saved && typeof saved === 'object') {
          capabilityRow(list, translate('source.google-refresh-date'),
            saved.refresh_date || translate('common.unavailable'));
          capabilityRow(list, translate('source.google-observation-week'),
            saved.observation_week || translate('common.unavailable'));
          capabilityRow(list, translate('source.google-weekly-rows'),
            Number.isInteger(saved.query_rows_received)
              ? new Intl.NumberFormat(document.documentElement.lang || 'vi')
                .format(saved.query_rows_received) : translate('common.unavailable'));
          capabilityRow(list, translate('source.google-bytes-processed'),
            Number.isInteger(saved.bytes_processed)
              ? new Intl.NumberFormat(document.documentElement.lang || 'vi')
                .format(saved.bytes_processed) : translate('common.unavailable'));
          if (typeof saved.cache_hit === 'boolean') {
            capabilityRow(list, translate('source.google-bq-cache-hit'),
              translate(saved.cache_hit ? 'common.enabled' : 'common.disabled'));
          }
          const rssRequestCount = saved.rss_provider_request_count;
          capabilityRow(list, translate('source.google-rss-status'),
            localizedStatus(saved.rss_status, translate));
          capabilityRow(list, translate('source.google-rss-provider-time'),
            saved.rss_provider_data_at || translate('common.unavailable'));
          if (Number.isInteger(rssRequestCount)) {
            capabilityRow(list, translate('source.google-rss-requests'),
              new Intl.NumberFormat(document.documentElement.lang || 'vi')
                .format(rssRequestCount));
          }
          const delivered = ['SUCCESS', 'PARTIAL'].includes(savedFetch?.status)
            ? saved.delivery_state : null;
          capabilityRow(list, translate('source.google-delivery'),
            delivered ? translate(`fetch.delivery.${delivered}`) : translate('common.unavailable'));
        }
      }
      if (descriptor.source_id === 'google_trends_bulk') {
        const schedule = capabilities?.refresh_schedule?.sources?.[descriptor.source_id];
        const policy = capabilities?.refresh_schedule || {};
        if (schedule && schedule.status !== 'UNAVAILABLE') {
          const userTriggered = schedule.user_triggered_only === true;
          const slots = Array.isArray(schedule.slots) ? schedule.slots.join(' · ') : '';
          capabilityRow(list, translate('source.refresh-schedule'), userTriggered
            ? translate('source.refresh-user-triggered')
            : slots ? translate('source.refresh-schedule-summary', {
              slots,
              timezone: schedule.timezone || policy.timezone || 'Asia/Ho_Chi_Minh',
              spacing: schedule.minimum_spacing_hours || policy.minimum_spacing_hours || 8,
              count: schedule.max_attempts_per_day || policy.max_attempts_per_day || 3,
            }) : translate('common.unavailable'));
          const next = userTriggered ? translate('source.refresh-user-triggered')
            : schedule.initial_acceptance_available
              ? translate('source.refresh-initial-available')
              : scheduleTimestamp(schedule.next_eligible_at, schedule.timezone || policy.timezone);
          capabilityRow(list, translate('source.refresh-next'),
            next || translate('common.unavailable'));
          capabilityRow(list, translate('source.refresh-last'),
            scheduleTimestamp(schedule.last_attempt_at, schedule.timezone || policy.timezone)
              || translate('common.unavailable'));
        }
      }
      if (workspaceSummary) {
        const evidence = workspaceSummary.source_observation_counts?.find(item => item.source_id === descriptor.source_id);
        const records = Number.isInteger(evidence?.records) ? evidence.records : 0;
        const number = new Intl.NumberFormat(document.documentElement.lang || 'vi');
        capabilityRow(list, translate('sources.workspace-observations'), number.format(records));
        if (records) {
          capabilityRow(list, translate('sources.workspace-latest-observation'),
            evidence.latest_observation_date || translate('common.unavailable'));
          capabilityRow(list, translate('sources.workspace-collected-at'),
            evidence.latest_collected_at || translate('common.unavailable'));
          capabilityRow(list, translate('sources.workspace-data-modes'),
            Array.isArray(evidence.data_modes) && evidence.data_modes.length
              ? evidence.data_modes.join(', ') : translate('common.unavailable'));
        }
      }
      const categoryLabel=translate(`sources.category.${descriptor.category}`);
      for (const [label,value] of [[translate('sources.category'),categoryLabel.startsWith('sources.category.')?descriptor.category:categoryLabel],[translate('sources.metric'),`${localizedMetric(descriptor.metric?.name,'metric',translate)} (${localizedMetric(descriptor.metric?.unit,'unit',translate)})`],[translate('sources.scope'),localizedSourceText(descriptor,'scope',descriptor.market_scope,translate)],[translate('sources.quota'),translate('sources.quota-unknown')]]) {
        const dt=document.createElement('dt'); dt.textContent=label; const dd=document.createElement('dd'); dd.textContent=value; const row=document.createElement('div'); row.append(dt,dd); list.append(row);
      }
      const details=document.createElement('details'); details.className='source-capability-details';
      details.dataset.sourceId = descriptor.source_id;
      const detailSummary=document.createElement('summary'); detailSummary.textContent=translate('phoenix.source-details'); details.append(detailSummary,list);
      try {
        const url=new URL(descriptor.documentation_url);
        if(url.protocol==='https:'&&!url.username&&!url.password){const link=document.createElement('a');link.textContent=translate('sources.official-docs');link.href=url.href;link.target='_blank';link.rel='noopener noreferrer';details.append(link);}
      } catch { /* An absent or invalid provider link is not shown. */ }
      card.append(details);
      const ready = readySourceIds.has(descriptor.source_id);
      const display = sourceCapabilityDisplay(ready, stale);
      card.classList.toggle('source-card--active',display.active);
      badge.textContent = translate(display.badgeKey);
      badge.classList.toggle('pill--green',display.active);
      badge.classList.toggle('pill--gray',!display.active);
      grid.append(card);
      const sourceButton = document.createElement('button');
      sourceButton.type = 'button';
      sourceButton.className = 'source-list-item';
      sourceButton.dataset.sourceId = descriptor.source_id;
      sourceButton.setAttribute('aria-pressed', 'false');
      const sourceIcon = createSourceMark(descriptor.source_id);
      sourceIcon.classList.add('source-list-logo');
      const sourceCopy = document.createElement('span');
      sourceCopy.className = 'source-list-copy';
      const sourceName = document.createElement('strong');
      sourceName.textContent = descriptor.display_name || descriptor.source_id;
      const sourceStatus = document.createElement('small');
      sourceStatus.textContent = translate(display.statusKey);
      sourceCopy.append(sourceName, sourceStatus);
      sourceButton.append(sourceIcon, sourceCopy);
      sourceButton.addEventListener('click', () => showSourceDetail(descriptor.source_id, translate, workspaceSummary));
      (ready ? readyList : lockedList)?.append(sourceButton);
    }
    if (descriptors.size) {
      const first = [...descriptors.values()].find(item => readySourceIds.has(item.source_id))
        || descriptors.values().next().value;
      if (first) showSourceDetail(first.source_id, translate, workspaceSummary);
    }
  }

  const activeCount = document.querySelector('#metric-active-sources');
  const activeNote = document.querySelector('#metric-active-sources-note');
  if (activeCount) {
    const count = Array.isArray(capabilities?.sources)
      ? enabledFetchSourceIds(capabilities).length
      : null;
    activeCount.textContent = count == null || stale ? '—'
      : new Intl.NumberFormat(document.documentElement.lang || 'vi').format(count);
    if (activeNote) activeNote.textContent = stale
      ? translate('metric.active-sources-last-known', { count: count == null ? '—' : new Intl.NumberFormat(document.documentElement.lang || 'vi').format(count) })
      : translate('metric.active-sources-help');
  }
  const sidebarStatus = document.querySelector('#sidebar-source-status');
  const sidebarDot = document.querySelector('#sidebar-source-dot');
  const mainStatus = document.querySelector('#main-source-status');
  const sourceList = Array.isArray(capabilities?.sources) ? capabilities.sources : null;
  const enabledSourceCount = sourceList ? readySourceIds.size : undefined;
  if (sidebarStatus) {
    sidebarStatus.textContent = sourceList && stale
      ? translate('source.sidebar-last-known-summary', { enabled: enabledSourceCount, total: sourceList.length })
      : sourceList
      ? translate('source.sidebar-summary', { enabled: enabledSourceCount, total: sourceList.length })
      : translate('common.unavailable');
  }
  if (mainStatus) {
    mainStatus.textContent = sourceList && stale
      ? translate('source.sidebar-last-known-summary', { enabled: enabledSourceCount, total: sourceList.length })
      : sourceList
      ? translate('source.sidebar-summary', { enabled: enabledSourceCount, total: sourceList.length })
      : translate('common.unavailable');
    mainStatus.classList.toggle('pill--green', !stale && enabledSourceCount > 0);
    mainStatus.classList.toggle('pill--gray', stale || !(enabledSourceCount > 0));
  }
  if (sidebarDot) sidebarDot.className = `status-dot ${!stale && enabledSourceCount > 0 ? 'status-dot--green' : 'status-dot--muted'}`;
}

export function showSourceDetail(sourceId, translate = (key) => key, workspaceSummary = null) {
  const card = [...(document.querySelector('#source-registry-list')?.children || [])]
    .find((item) => item.dataset.sourceId === sourceId);
  const panel = document.querySelector('#source-center-detail');
  const details = card?.querySelector('.source-capability-details');
  if (!card || !panel || !details) return false;

  document.querySelectorAll('.source-list-item').forEach((item) => {
    const selected = item.dataset.sourceId === sourceId;
    item.classList.toggle('is-selected', selected);
    item.setAttribute('aria-pressed', String(selected));
  });
  const heading = document.createElement('div');
  heading.className = 'source-detail-heading';
  const name = document.createElement('h2');
  name.textContent = card.querySelector('h2')?.textContent || sourceId;
  const summary = card.querySelector(':scope > p')?.cloneNode(true);
  const status = card.querySelector('.source-card-badges > span')?.cloneNode(true);
  heading.append(name);
  if (status) heading.append(status);
  panel.replaceChildren(heading);
  if (summary) panel.append(summary);
  const descriptor = sourceDescriptors.get(sourceId);
  const rows = document.createElement('dl');
  rows.className = 'detail-list';
  const saved = workspaceSourceFetch(workspaceSummary, sourceId)
    || descriptor?.last_saved_fetch || {};
  const readiness = descriptor?.operational_readiness || descriptor?.configuration_status
    || descriptor?.adapter_status;
  capabilityRow(rows, translate('sources.connection-status'), readiness
    ? currentOrLastKnownStatus(readiness, sourceCapabilitiesStale, translate)
    : translate('common.unavailable'));
  capabilityRow(rows, translate('sources.latest-fetch'), savedFetchSummary(saved, translate));
  if (sourceId === 'wikimedia_pageviews_top_per_country') {
    const delivered = ['SUCCESS', 'PARTIAL'].includes(saved.status)
      ? saved.delivery_state : null;
    capabilityRow(rows, translate('source.latest-delivery'),
      delivered ? translate(`fetch.delivery.${delivered}`) : translate('common.unavailable'));
  }
  if (sourceId === 'google_trends_youtube_search') {
    capabilityRow(rows, translate('sources.import-mode'),
      translate('sources.official-csv-import'));
    capabilityRow(rows, translate('sources.geography'), saved.geography || translate('common.unavailable'));
    capabilityRow(rows, translate('sources.observation-period'),
      saved.observation_period?.start && saved.observation_period?.end
        ? saved.observation_period.start + ' — ' + saved.observation_period.end
        : translate('common.unavailable'));
    const coverage = saved.coverage || {};
    capabilityRow(rows, translate('sources.top-coverage'),
      Number.isInteger(coverage.top_rows) ? String(coverage.top_rows) : translate('common.unavailable'));
    capabilityRow(rows, translate('sources.rising-coverage'),
      Number.isInteger(coverage.rising_rows) ? String(coverage.rising_rows) : translate('common.unavailable'));
    capabilityRow(rows, translate('sources.freshness'),
      saved.fetched_at ? scheduleTimestamp(saved.fetched_at) : translate('common.unavailable'));
  }
  const recordCount = Number.isInteger(saved.record_count) && saved.record_count >= 0
    ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(saved.record_count)
    : translate('common.unavailable');
  capabilityRow(rows, translate('sources.data-count'), recordCount);
  if (sourceId === 'google_trends_bulk' && saved.google_coverage) {
    const coverage = saved.google_coverage;
    const number = (value) => Number.isInteger(value)
      ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(value)
      : translate('common.unavailable');
    capabilityRow(rows, translate('source.google-refresh-date'),
      coverage.refresh_date || translate('common.unavailable'));
    capabilityRow(rows, translate('source.google-observation-week'),
      coverage.observation_week || translate('common.unavailable'));
    capabilityRow(rows, translate('source.google-weekly-rows'), number(coverage.query_rows_received));
    capabilityRow(rows, translate('source.google-bytes-processed'), number(coverage.bytes_processed));
    if (typeof coverage.cache_hit === 'boolean') {
      capabilityRow(rows, translate('source.google-bq-cache-hit'),
        translate(coverage.cache_hit ? 'common.enabled' : 'common.disabled'));
    }
    capabilityRow(rows, translate('source.google-rss-status'),
      localizedStatus(coverage.rss_status, translate));
    capabilityRow(rows, translate('source.google-rss-provider-time'),
      coverage.rss_provider_data_at || translate('common.unavailable'));
    if (Number.isInteger(coverage.rss_provider_request_count)) {
      capabilityRow(rows, translate('source.google-rss-requests'),
        number(coverage.rss_provider_request_count));
    }
  }
  const quotaState = descriptor?.provider_quota_status;
  capabilityRow(rows, translate('sources.quota'), quotaState
    ? localizedStatus(quotaState, translate) : translate('sources.quota-unknown'));
  capabilityRow(rows, translate('sources.metric'), descriptor?.metric
    ? `${localizedMetric(descriptor.metric.name, 'metric', translate)} (${localizedMetric(descriptor.metric.unit, 'unit', translate)})`
    : translate('common.unavailable'));
  capabilityRow(rows, translate('sources.scope'), descriptor
    ? localizedSourceText(descriptor, 'scope', descriptor.market_scope, translate)
    : translate('common.unavailable'));
  if (workspaceSummary) {
    const evidence = workspaceSummary.source_observation_counts?.find(item => item.source_id === sourceId);
    const number = new Intl.NumberFormat(document.documentElement.lang || 'vi');
    capabilityRow(rows, translate('sources.workspace-observations'),
      Number.isInteger(evidence?.records) ? number.format(evidence.records) : translate('common.unavailable'));
    if (evidence?.records) {
      capabilityRow(rows, translate('sources.workspace-latest-observation'),
        evidence.latest_observation_date || translate('common.unavailable'));
      capabilityRow(rows, translate('sources.workspace-collected-at'),
        evidence.latest_collected_at || translate('common.unavailable'));
      capabilityRow(rows, translate('sources.workspace-data-modes'),
        evidence.data_modes?.length ? evidence.data_modes.join(', ') : translate('common.unavailable'));
      for (const profile of workspaceSummary.metric_profiles?.filter(item => item.source_id === sourceId) || []) {
        const label = `${profile.metric} (${profile.unit})`;
        const geographies = profile.geographies || [];
        const geographySummary = geographies.length > 5
          ? `${number.format(geographies.length)} (${geographies.slice(0, 5).join(', ')} +${geographies.length - 5})`
          : geographies.join(', ');
        const geography = geographies.length
          ? `${translate('sources.geography')}: ${geographySummary}`
          : translate('common.unavailable');
        capabilityRow(rows, label, `${number.format(profile.observations)} · ${geography} · ${profile.data_modes.join(', ') || translate('common.unavailable')}`);
      }
    }
  }
  if (typeof saved.error_code === 'string' && saved.error_code) {
    const errorKey = `fetch.source-error.${saved.error_code}`;
    const errorLabel = translate(errorKey);
    capabilityRow(rows, translate('sources.latest-error'), errorLabel === errorKey ? saved.error_code : errorLabel);
  }
  panel.append(rows);
  const docs = details.querySelector('a[href]')?.cloneNode(true);
  if (docs) panel.append(docs);
  return true;
}

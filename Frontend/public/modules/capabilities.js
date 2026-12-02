import { getJson } from './api.js';
import { createSourceMark } from './source-brand.js';

const CAPABILITIES_REQUEST_TIMEOUT_MS = 55_000;
const CAPABILITY_RETRY_DELAYS_MS = Object.freeze([2_000, 5_000, 10_000]);
const CAPABILITIES_CACHE_KEY = 'trendscout.public-capabilities.v1';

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
  "youtube_video_search": {
    "meaning": "Position in query-scoped YouTube search results",
    "scope": "US regionCode filter; not author or viewer residence"
  },
  "google_web_serp": {
    "meaning": "Position in the returned Google SERP sample",
    "scope": "Google gl=us localization filter; not author or viewer residence"
  },
  "bing_web_serp": {
    "meaning": "Position in the returned Bing SERP sample",
    "scope": "Bing mkt=en-US localization filter; not author or viewer residence"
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
    .filter((source) => source?.enabled_for_current_operation === true)
    .map((source) => source.source_id)
    .filter((sourceId) => typeof sourceId === 'string');
}

const YOUTUBE_APPROVAL_STATUSES = Object.freeze([
  'APPROVED_FOR_LOCAL_RUNTIME',
  'APPROVED_FOR_VERCEL_SHARED_RUNTIME',
  'APPROVED_FOR_VERCEL_POSTGRES_RUNTIME',
]);

export function sourceAvailableForOperation(source, capabilities) {
  if (source?.enabled_for_current_operation !== true
      || source?.operational_readiness === 'BLOCKED') return false;
  return source.source_id !== 'youtube_video_search'
    || YOUTUBE_APPROVAL_STATUSES.includes(capabilities?.youtube_workflow?.approval_status);
}

export function enabledFetchSourceIds(capabilities) {
  const sources = new Map((Array.isArray(capabilities?.sources) ? capabilities.sources : [])
    .map((source) => [source?.source_id, source]));
  return enabledSourceIds(capabilities).filter((sourceId) => {
    const source = sources.get(sourceId);
    return sourceAvailableForOperation(source, capabilities);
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
    google_web_serp: 'fetch.source.google',
    bing_web_serp: 'fetch.source.bing',
    youtube_video_search: 'fetch.source.youtube',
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

function renderSerpApiProviderBudget(capabilities, translate) {
  const section = document.querySelector('#serpapi-provider-budget');
  const values = document.querySelector('#serpapi-provider-budget-values');
  if (!section || !values) return;
  const sourceIds = new Set((Array.isArray(capabilities?.sources) ? capabilities.sources : [])
    .map((source) => source?.source_id));
  section.hidden = !sourceIds.has('google_web_serp') && !sourceIds.has('bing_web_serp');
  values.replaceChildren();
  if (section.hidden) return;
  const quota = capabilities?.google_quota || {};
  const provider = quota.provider_account || {};
  const workflow = capabilities?.google_workflow || {};
  const googleAllocation = quota.serpapi_google || quota.serpapi;
  const bingAllocation = quota.serpapi_bing;
  const format = (value) => Number.isInteger(value)
    ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(value)
    : translate('common.unavailable');
  const observed = provider.observed_at ? new Date(provider.observed_at) : null;
  const checkedAt = observed && !Number.isNaN(observed.getTime())
    ? new Intl.DateTimeFormat(document.documentElement.lang || 'vi', {dateStyle:'medium',timeStyle:'short'}).format(observed)
    : translate('common.unavailable');
  capabilityRow(values, translate('sources.provider-status'),
    localizedStatus(quota.provider_account_status || workflow.account_api, translate));
  capabilityRow(values, translate('sources.provider-usage'), translate('source.provider-quota-summary', {
    limit: format(provider.monthly_limit), used: format(provider.month_to_date_searches),
    remaining: format(provider.monthly_remaining ?? provider.total_remaining),
  }));
  capabilityRow(values, translate('sources.provider-reserve'),
    format(workflow.cross_machine_reserve));
  capabilityRow(values, translate('sources.provider-reset'),
    provider.plan_renewal_date || translate('common.unavailable'));
  capabilityRow(values, translate('sources.provider-checked'), checkedAt);
  capabilityRow(values, translate('sources.google-allocation'),
    googleAllocation?.monthly?.limit == null ? translate('common.unavailable')
      : translate('sources.local-allocation-summary', {
        limit: format(googleAllocation.monthly.limit),
        used: format(googleAllocation.monthly.used),
        remaining: format(googleAllocation.monthly.remaining),
      }));
  capabilityRow(values, translate('sources.bing-allocation'),
    bingAllocation?.monthly?.limit == null ? translate('common.unavailable')
      : translate('sources.local-allocation-summary', {
        limit: format(bingAllocation.monthly.limit),
        used: format(bingAllocation.monthly.used),
        remaining: format(bingAllocation.monthly.remaining),
      }));
}

function renderYouTubeBudget(capabilities, translate) {
  const section = document.querySelector('#youtube-provider-budget');
  const values = document.querySelector('#youtube-provider-budget-values');
  if (!section || !values) return;
  const source = (capabilities?.sources || []).find((item) =>
    item?.source_id === 'youtube_video_search');
  section.hidden = !source;
  values.replaceChildren();
  if (!source) return;

  const workflow = capabilities?.youtube_workflow || {};
  const quota = capabilities?.youtube_quota || {};
  const schedule = capabilities?.refresh_schedule?.sources?.youtube_video_search || {};
  const saved = source.last_saved_fetch || {};
  const formatCount = (value) => Number.isInteger(value) && value >= 0
    ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(value)
    : translate('common.unavailable');
  const time = (value, zone = 'Asia/Ho_Chi_Minh') =>
    scheduleTimestamp(value, zone) || translate('common.unavailable');
  const manualMode = workflow.runtime_mode === 'OWNER_MANUAL_LIVE';

  capabilityRow(values, translate('sources.youtube-provider'), workflow.provider || 'YouTube Data API v3');
  capabilityRow(values, translate('sources.youtube-runtime-mode'),
    localizedStatus(workflow.runtime_mode || 'NOT_CONFIGURED', translate));
  capabilityRow(values, translate('sources.youtube-approval'),
    localizedStatus(workflow.approval_status || source.approval_status, translate));
  capabilityRow(values, translate('sources.youtube-policy-status'),
    localizedStatus(workflow.policy_status, translate));
  capabilityRow(values, translate('sources.youtube-policy-version'),
    typeof workflow.policy_version === 'string' && workflow.policy_version
      ? workflow.policy_version : translate('common.unavailable'));
  capabilityRow(values, translate('sources.youtube-user-agreement'),
    localizedStatus(workflow.policy_agreement_required ? 'REQUIRED' : 'NOT_REQUIRED', translate));
  capabilityRow(values, translate('sources.youtube-key'),
    localizedStatus(workflow.configuration_status || source.configuration_status, translate));
  capabilityRow(values, translate('sources.youtube-host'),
    localizedStatus(workflow.live_host_status || 'NOT_DESIGNATED', translate));
  capabilityRow(values, translate('sources.youtube-provider-quota'),
    localizedStatus(quota.provider_quota?.status || 'UNKNOWN', translate));
  capabilityRow(values, translate('sources.youtube-search-budget'),
    `${translate('source.quota-daily')}: ${quotaUse(quota.search?.daily, translate)} · ${translate('source.quota-monthly')}: ${quotaUse(quota.search?.monthly, translate)}`);
  capabilityRow(values, translate('sources.youtube-other-budget'),
    `${translate('source.quota-daily')}: ${quotaUnitUse(quota.other_methods?.daily, translate)} · ${translate('source.quota-monthly')}: ${quotaUnitUse(quota.other_methods?.monthly, translate)}`);
  capabilityRow(values, translate('sources.youtube-next-reset'),
    time(quota.search?.daily?.reset_at, 'America/Los_Angeles'));
  capabilityRow(values, translate('sources.youtube-last-request'),
    time(quota.last_provider_request_at, 'America/Los_Angeles'));
  capabilityRow(values, translate('sources.youtube-last-attempt-reserved'),
    time(quota.last_attempt_reserved_at, 'America/Los_Angeles'));
  capabilityRow(values, translate('sources.youtube-last-observation'),
    time(saved.last_successful_observation_at || saved.fetched_at || null));
  capabilityRow(values, translate('sources.youtube-last-cached-delivery'),
    time(saved.last_cache_delivery_at));
  const observationAt = saved.last_successful_observation_at || saved.fetched_at;
  const fetchedAt = observationAt ? new Date(observationAt) : null;
  const ageHours = fetchedAt && !Number.isNaN(fetchedAt.getTime())
    ? Math.max(0, Math.floor((Date.now() - fetchedAt.getTime()) / 3_600_000)) : null;
  capabilityRow(values, translate('sources.youtube-cache-age'), ageHours === null
    ? translate('common.unavailable')
    : translate('sources.youtube-cache-age-hours', { hours: formatCount(ageHours) }));
  capabilityRow(values, translate('sources.youtube-last-delivery'),
    saved.delivery_state ? translate(`fetch.delivery.${saved.delivery_state}`)
      : translate('common.unavailable'));
  capabilityRow(values, translate('sources.youtube-last-request-count'),
    saved.youtube_coverage && Number.isInteger(saved.youtube_coverage.provider_request_count)
      ? formatCount(saved.youtube_coverage.provider_request_count)
      : translate('common.unavailable'));
  capabilityRow(values, translate('sources.youtube-cache-status'),
    saved.youtube_coverage?.cache_freshness
      ? translate(`fetch.delivery.${saved.youtube_coverage.cache_freshness}`)
      : saved.youtube_coverage?.cache_status || translate('common.unavailable'));
  capabilityRow(values, translate('sources.youtube-result-count'),
    formatCount(saved.last_successful_observation_record_count ?? saved.record_count));
  capabilityRow(values, translate('sources.youtube-last-error'),
    saved.error_code || translate('common.unavailable'));
  capabilityRow(values, translate('source.refresh-schedule'),
    manualMode ? translate('source.refresh-owner-manual') : Array.isArray(schedule.slots)
      ? `${schedule.slots.join(' · ')} · ${schedule.timezone || 'Asia/Ho_Chi_Minh'}`
      : translate('common.unavailable'));
  capabilityRow(values, translate('source.refresh-next'),
    manualMode ? translate('source.refresh-user-triggered')
      : time(schedule.next_eligible_at, schedule.timezone || 'Asia/Ho_Chi_Minh'));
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
    .map((source) => source?.source_id).filter((sourceId) => typeof sourceId === 'string'));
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

function localizedStatus(value, translate) {
  if (value === true) return translate('common.enabled');
  if (value === false) return translate('common.disabled');
  if (typeof value !== 'string' || !value) return translate('source.status-unknown');
  return translate('source.status.' + value.toLowerCase());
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

function quotaUse(value, translate) {
  if (!value || !Number.isInteger(value.used) || !Number.isInteger(value.limit)
      || !Number.isInteger(value.remaining)) return translate('common.unavailable');
  const format = (number) => new Intl.NumberFormat(document.documentElement.lang || 'vi').format(number);
  return translate('source.quota-use', {
    used: format(value.used), limit: format(value.limit), remaining: format(value.remaining),
  });
}

function quotaUnitUse(value, translate) {
  if (!value || !Number.isInteger(value.units_reserved)
      || !Number.isInteger(value.units_limit)
      || !Number.isInteger(value.units_remaining)) return translate('common.unavailable');
  const format = (number) => new Intl.NumberFormat(document.documentElement.lang || 'vi').format(number);
  return translate('source.quota-use', {
    used: format(value.units_reserved), limit: format(value.units_limit),
    remaining: format(value.units_remaining),
  });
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

function scheduleTimestamp(value, timezone) {
  const timestamp = typeof value === 'string' ? new Date(value) : null;
  return timestamp && !Number.isNaN(timestamp.getTime())
    ? new Intl.DateTimeFormat(document.documentElement.lang || 'vi', {
      dateStyle: 'medium', timeStyle: 'short', timeZone: timezone,
    }).format(timestamp)
    : null;
}

export function renderSourceCapabilities(capabilities, translate, { stale = false } = {}) {
  sourceCapabilitiesStale = stale === true;
  renderSerpApiProviderBudget(capabilities, translate);
  renderYouTubeBudget(capabilities, translate);
  const descriptors = new Map((Array.isArray(capabilities?.sources) ? capabilities.sources : []).map(source => [source.source_id, source]));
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
      const card=document.createElement('article'); card.className='panel source-card';
      card.dataset.sourceId = descriptor.source_id;
      const head=document.createElement('div'); head.className='source-card-head';
      const icon=createSourceMark(descriptor.source_id, { showExistingLogo: false }); icon.classList.add('source-monogram');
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
        value.textContent = field === null ? savedFetchSummary(descriptor.last_saved_fetch,translate)
          : status;
        const row=document.createElement('div'); row.append(label,value); list.append(row);
      }
      if (descriptor.source_id === 'google_web_serp') {
        const workflow = capabilities?.google_workflow || {};
        const quota = capabilities?.google_quota || {};
        const googleSerpQuota = quota.serpapi_google || quota.serpapi;
        capabilityRow(list, translate('source.google-trends-discovery'), localizedStatus(workflow.trends_discovery, translate));
        capabilityRow(list, translate('source.google-rss-discovery'), localizedStatus(workflow.rss_discovery, translate));
        capabilityRow(list, translate('source.google-serp-verification'), localizedStatus(workflow.serp_verification, translate));
        capabilityRow(list, translate('source.google-account-api'), localizedStatus(workflow.account_api, translate));
        capabilityRow(list, translate('source.google-serpapi-budget'),
          `${translate('source.quota-daily')}: ${quotaUse(googleSerpQuota?.daily, translate)} · ${translate('source.quota-monthly')}: ${quotaUse(googleSerpQuota?.monthly, translate)}`);
        capabilityRow(list, translate('source.google-rss-budget'),
          `${translate('source.quota-daily')}: ${quotaUse(quota.google_rss?.daily, translate)} · ${translate('source.quota-monthly')}: ${quotaUse(quota.google_rss?.monthly, translate)}`);
        const provider = quota.provider_account || {};
        const formatProviderCount = (value) => Number.isInteger(value)
          ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(value)
          : translate('common.unavailable');
        capabilityRow(list, translate('source.google-provider-quota'), translate('source.provider-quota-summary', {
          limit: formatProviderCount(provider.monthly_limit),
          used: formatProviderCount(provider.month_to_date_searches),
          remaining: formatProviderCount(provider.monthly_remaining ?? provider.total_remaining),
        }));
        capabilityRow(list, translate('source.google-provider-reset'),
          provider.plan_renewal_date || translate('common.unavailable'));
        capabilityRow(list, translate('source.google-provider-remaining'),
          formatProviderCount(provider.total_remaining));
        const saved = descriptor.last_saved_fetch?.google_coverage;
        if (saved && typeof saved === 'object') {
          const modeKey = saved.discovery_mode === 'RSS_LIMITED_DISCOVERY'
            ? 'fetch.discovery.rss-limited' : 'fetch.discovery.trending-now';
          const count = Number.isInteger(saved.trending_candidate_count)
            ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(saved.trending_candidate_count)
            : translate('common.unavailable');
          const verified = Number.isInteger(saved.serp_verified_candidate_count)
            ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(saved.serp_verified_candidate_count)
            : translate('common.unavailable');
          capabilityRow(list, translate('source.google-latest-discovery'),
            `${translate(modeKey)} · ${translate('fetch.google-counts', { candidates: count, verified })}`);
          capabilityRow(list, translate('source.google-source-time'),
            saved.provider_data_at || saved.provider_created_at || translate('common.unavailable'));
          const delivered = ['SUCCESS', 'PARTIAL'].includes(descriptor.last_saved_fetch?.status)
            ? saved.delivery_state : null;
          capabilityRow(list, translate('source.google-delivery'),
            delivered ? translate(`fetch.delivery.${delivered}`) : translate('common.unavailable'));
        }
      }
      if (descriptor.source_id === 'bing_web_serp') {
        const workflow = capabilities?.google_workflow || {};
        const quota = capabilities?.google_quota || {};
        const allocation = quota.serpapi_bing;
        capabilityRow(list, translate('source.bing-serp-verification'),
          localizedStatus(workflow.bing_serp_verification, translate));
        capabilityRow(list, translate('source.bing-serpapi-budget'),
          `${translate('source.quota-daily')}: ${quotaUse(allocation?.daily, translate)} · ${translate('source.quota-monthly')}: ${quotaUse(allocation?.monthly, translate)}`);
        const saved = descriptor.last_saved_fetch;
        if (saved && ['SUCCESS', 'PARTIAL'].includes(saved.status)) {
          capabilityRow(list, translate('source.bing-latest-fetch'),
            savedFetchSummary(saved, translate));
          const coverage = saved.bing_coverage;
          if (coverage && typeof coverage === 'object') {
            if (typeof coverage.query === 'string') {
              capabilityRow(list, translate('source.bing-latest-query'), coverage.query);
            }
            const resultCount = Number.isInteger(coverage.accepted_result_count)
              ? new Intl.NumberFormat(document.documentElement.lang || 'vi')
                .format(coverage.accepted_result_count)
              : translate('common.unavailable');
            capabilityRow(list, translate('source.bing-latest-results'), resultCount);
            capabilityRow(list, translate('source.bing-latest-delivery'),
              coverage.delivery_state
                ? translate(`fetch.delivery.${coverage.delivery_state}`)
                : translate('common.unavailable'));
            capabilityRow(list, translate('source.bing-latest-provider-time'),
              coverage.provider_created_at || translate('common.unavailable'));
            capabilityRow(list, translate('source.bing-latest-cache'),
              coverage.provider_cache_state || translate('common.unavailable'));
          }
        }
      }
      if (['google_web_serp', 'bing_web_serp'].includes(descriptor.source_id)) {
        const schedule = capabilities?.refresh_schedule?.sources?.[descriptor.source_id];
        const policy = capabilities?.refresh_schedule || {};
        if (schedule && schedule.status !== 'UNAVAILABLE') {
          const slots = Array.isArray(schedule.slots) ? schedule.slots.join(' · ') : '';
          capabilityRow(list, translate('source.refresh-schedule'),
            slots ? translate('source.refresh-schedule-summary', {
              slots,
              timezone: schedule.timezone || policy.timezone || 'Asia/Ho_Chi_Minh',
              spacing: schedule.minimum_spacing_hours || policy.minimum_spacing_hours || 8,
              count: schedule.max_attempts_per_day || policy.max_attempts_per_day || 3,
            }) : translate('common.unavailable'));
          const next = schedule.initial_acceptance_available
            ? translate('source.refresh-initial-available')
            : scheduleTimestamp(schedule.next_eligible_at, schedule.timezone || policy.timezone);
          capabilityRow(list, translate('source.refresh-next'),
            next || translate('common.unavailable'));
          capabilityRow(list, translate('source.refresh-last'),
            scheduleTimestamp(schedule.last_attempt_at, schedule.timezone || policy.timezone)
              || translate('common.unavailable'));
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
      sourceButton.addEventListener('click', () => showSourceDetail(descriptor.source_id, translate));
      (ready ? readyList : lockedList)?.append(sourceButton);
    }
    if (descriptors.size) {
      const first = [...descriptors.values()].find(item => readySourceIds.has(item.source_id))
        || descriptors.values().next().value;
      if (first) showSourceDetail(first.source_id, translate);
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

export function showSourceDetail(sourceId, translate = (key) => key) {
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
  const saved = descriptor?.last_saved_fetch || {};
  const readiness = descriptor?.operational_readiness || descriptor?.configuration_status
    || descriptor?.adapter_status;
  capabilityRow(rows, translate('sources.connection-status'), readiness
    ? currentOrLastKnownStatus(readiness, sourceCapabilitiesStale, translate)
    : translate('common.unavailable'));
  capabilityRow(rows, translate('sources.latest-fetch'), savedFetchSummary(saved, translate));
  const recordCount = Number.isInteger(saved.record_count) && saved.record_count >= 0
    ? new Intl.NumberFormat(document.documentElement.lang || 'vi').format(saved.record_count)
    : translate('common.unavailable');
  capabilityRow(rows, translate('sources.data-count'), recordCount);
  const quotaState = descriptor?.provider_quota_status;
  capabilityRow(rows, translate('sources.quota'), quotaState
    ? localizedStatus(quotaState, translate) : translate('sources.quota-unknown'));
  capabilityRow(rows, translate('sources.metric'), descriptor?.metric
    ? `${localizedMetric(descriptor.metric.name, 'metric', translate)} (${localizedMetric(descriptor.metric.unit, 'unit', translate)})`
    : translate('common.unavailable'));
  capabilityRow(rows, translate('sources.scope'), descriptor
    ? localizedSourceText(descriptor, 'scope', descriptor.market_scope, translate)
    : translate('common.unavailable'));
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

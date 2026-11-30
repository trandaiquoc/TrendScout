import { getJson } from './api.js';
import { formatDate, formatNumber, formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';

const VIDEO_PAGE_SIZE = 30;
const SOURCE_LABELS = {
  wikimedia_pageviews_top_per_country: 'social.source.wikimedia',
  google_web_serp: 'social.source.google',
  bing_web_serp: 'social.source.bing',
};

const $ = (selector) => document.querySelector(selector);

function node(tag, value = '', className = '') {
  const result = document.createElement(tag);
  if (value !== '') result.textContent = String(value);
  if (className) result.className = className;
  return result;
}

export function decodeProviderText(value) {
  if (typeof value !== 'string' || !value.includes('&')) return value;
  return value.replace(/&(?:amp|lt|gt|quot|apos|nbsp|#39|#\d+|#x[\da-f]+);/gi, (entity) => {
    const reference = entity.slice(1, -1).toLowerCase();
    const named = {
      amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0', '#39': "'",
    };
    if (Object.hasOwn(named, reference)) return named[reference];
    const radix = reference.startsWith('#x') ? 16 : 10;
    const digits = reference.slice(radix === 16 ? 2 : 1);
    const codePoint = Number.parseInt(digits, radix);
    if (!Number.isInteger(codePoint) || codePoint < 0 || codePoint > 0x10ffff
        || (codePoint >= 0xd800 && codePoint <= 0xdfff)) return entity;
    return String.fromCodePoint(codePoint);
  });
}

function field(labelKey, value) {
  const row = node('div');
  row.append(node('dt', t(labelKey)), node('dd', value || '—'));
  return row;
}

function publishedDate(value, locale) {
  if (typeof value !== 'string') return '—';
  return /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? formatDate(value, locale)
    : formatTimestamp(value, locale);
}

function sourceName(sourceId) {
  return t(SOURCE_LABELS[sourceId] || 'social.source.other');
}

function keywordHref(topic, source) {
  const params = new URLSearchParams({
    topic_category_id: topic.category_id,
    source: source.source_id,
    classification: 'CLASSIFIED',
  });
  return `/keywords?${params.toString()}`;
}

export function initializeSocialWorkspace() {
  const videoRoot = $('#social-videos');
  const topicRoot = $('#social-topics');
  const status = $('#social-status');
  const pager = $('#social-video-pager');
  const previous = $('#social-video-prev');
  const next = $('#social-video-next');
  const pageLabel = $('#social-video-page');
  let sequence = 0;
  let offset = 0;
  let latest = null;
  let failed = false;

  function renderVideos(data) {
    videoRoot.replaceChildren();
    const videos = Array.isArray(data?.videos) ? data.videos : [];
    const total = Number.isSafeInteger(data?.video_total) && data.video_total >= 0
      ? data.video_total : videos.length;
    const limit = Number.isSafeInteger(data?.video_limit) && data.video_limit > 0
      ? data.video_limit : VIDEO_PAGE_SIZE;
    const currentOffset = Number.isSafeInteger(data?.video_offset) && data.video_offset >= 0
      ? data.video_offset : offset;
    const locale = getLocale();

    if (!videos.length) {
      videoRoot.append(node('p', t('social.videos-empty'), 'fine-print'));
    }
    for (const video of videos) {
      if (!video || typeof video.video_id !== 'string'
          || !/^[A-Za-z0-9_-]{11}$/.test(video.video_id)
          || typeof video.title !== 'string' || !video.title.trim()) continue;
      const card = node('article', '', 'social-video-card');
      const heading = node('div', '', 'social-video-heading');
      heading.append(node('h3', decodeProviderText(video.title)));
      const source = node('a', t('social.open-video'), 'text-link');
      source.href = `https://www.youtube.com/watch?v=${video.video_id}`;
      source.target = '_blank';
      source.rel = 'noopener noreferrer';
      heading.append(source);
      card.append(heading);

      const details = node('dl', '', 'detail-list social-video-details');
      details.append(
        field('social.channel', decodeProviderText(video.channel_title)),
        field('social.published', publishedDate(video.published_at, locale)),
      );
      if (Number.isSafeInteger(video.result_rank) && video.result_rank > 0) {
        details.append(field('social.result-rank', formatNumber(video.result_rank, locale)));
      }
      if (video.query) details.append(field('social.query', video.query));
      if (video.market_filter) details.append(field('social.market', video.market_filter));
      if (video.language_filter) details.append(field('social.language', video.language_filter));
      details.append(
        field('social.collected', formatTimestamp(video.collected_at, locale)),
        field('social.expires', formatTimestamp(video.expires_at, locale)),
      );
      card.append(details);
      videoRoot.append(card);
    }

    const lastPage = total > 0 ? Math.ceil(total / limit) : 1;
    const currentPage = Math.floor(currentOffset / limit) + 1;
    pager.hidden = total <= limit;
    previous.disabled = currentOffset <= 0;
    next.disabled = currentOffset + limit >= total;
    pageLabel.textContent = t('social.page', { page: formatNumber(currentPage, locale) });
    pager.dataset.lastPage = String(lastPage);
  }

  function renderTopics(data) {
    topicRoot.replaceChildren();
    const topics = Array.isArray(data?.consumer_topics) ? data.consumer_topics : [];
    if (!topics.length) {
      topicRoot.append(node('p', t('social.topics-empty'), 'fine-print'));
      return;
    }
    const locale = getLocale();
    for (const topic of topics) {
      if (!topic || typeof topic.category_id !== 'string'
          || typeof topic.category_name !== 'string') continue;
      const card = node('article', '', 'social-topic-card');
      card.append(node('h3', topic.category_name));
      const sources = node('ul', '', 'social-topic-sources');
      for (const source of Array.isArray(topic.sources) ? topic.sources : []) {
        if (!source || typeof source.source_id !== 'string'
            || !Number.isSafeInteger(source.keyword_count) || source.keyword_count < 0) continue;
        const item = node('li');
        const count = formatNumber(source.keyword_count, locale);
        const link = node('a', `${t('social.topic-count', { count })} · ${sourceName(source.source_id)}`);
        link.href = keywordHref(topic, source);
        link.dataset.route = 'keywords';
        link.dataset.deepRoute = 'true';
        link.setAttribute('aria-label', `${t('social.topic-open')}: ${topic.category_name} · ${sourceName(source.source_id)}`);
        item.append(link);
        sources.append(item);
      }
      if (sources.childElementCount) {
        card.append(sources);
        topicRoot.append(card);
      }
    }
    if (!topicRoot.childElementCount) {
      topicRoot.append(node('p', t('social.topics-empty'), 'fine-print'));
    }
  }

  function render(data) {
    if (failed) {
      videoRoot.replaceChildren(node('p', t('social.videos-error'), 'fine-print'));
      topicRoot.replaceChildren(node('p', t('social.videos-error'), 'fine-print'));
      pager.hidden = true;
      status.textContent = t('social.videos-error');
      return;
    }
    renderVideos(data);
    renderTopics(data);
    status.textContent = t('social.loaded-status', {
      videos: formatNumber(data?.video_total ?? data?.videos?.length ?? 0, getLocale()),
      topics: formatNumber(data?.consumer_topics?.length ?? 0, getLocale()),
    });
  }

  async function load(nextOffset = offset) {
    offset = Math.max(0, Number.isSafeInteger(nextOffset) ? nextOffset : 0);
    const currentSequence = ++sequence;
    failed = false;
    status.textContent = t('common.loading');
    videoRoot.replaceChildren();
    topicRoot.replaceChildren();
    videoRoot.append(node('p', t('common.loading')));
    topicRoot.append(node('p', t('common.loading')));
    try {
      const params = new URLSearchParams({ limit: String(VIDEO_PAGE_SIZE), offset: String(offset) });
      const data = await getJson(`/api/v1/social/bootstrap?${params.toString()}`, { locale: getLocale() });
      if (currentSequence !== sequence) return;
      if (!data || !Array.isArray(data.videos) || !Array.isArray(data.consumer_topics)
          || !Number.isSafeInteger(data.video_total) || data.video_total < 0) {
        throw new Error('INVALID_SOCIAL_RESPONSE');
      }
      latest = data;
      render(data);
    } catch {
      if (currentSequence !== sequence) return;
      failed = true;
      latest = null;
      render({ videos: [], consumer_topics: [], video_total: 0, video_limit: VIDEO_PAGE_SIZE, video_offset: offset });
    }
  }

  previous.addEventListener('click', () => load(Math.max(0, offset - VIDEO_PAGE_SIZE)));
  next.addEventListener('click', () => load(offset + VIDEO_PAGE_SIZE));
  document.addEventListener('trendscout:locale', () => {
    if (latest) render(latest);
    else if (failed) render({ videos: [], consumer_topics: [] });
  });

  return { load, relocalize: () => { if (latest) render(latest); } };
}

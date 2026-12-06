/** @typedef {'wikimedia_pageviews_top_per_country'|'google_trends_bulk'} RuntimeSourceId */

const BRANDS = Object.freeze({
  wikimedia_pageviews_top_per_country: {
    mark: 'W', label: 'source.name.wikimedia', className: 'wikimedia', image: '/assets/wikimedia-logo.svg',
  },
  google_trends_bulk: {
    mark: 'G', label: 'source.name.google-trends', className: 'google', image: '/assets/google-logo.svg',
  },
});

/** Return a decorative, local source mark. Provider wordmarks are not recreated. */
export function createSourceMark(sourceId, { showExistingLogo = true } = {}) {
  const brand = BRANDS[sourceId];
  const mark = document.createElement('span');
  mark.className = `source-brand-mark source-brand-mark--${brand?.className || 'generic'}`;
  mark.setAttribute('aria-hidden', 'true');
  if (showExistingLogo && brand?.image) {
    const image = document.createElement('img');
    image.src = brand.image;
    image.alt = '';
    mark.append(image);
  } else {
    mark.textContent = brand?.mark || '•';
  }
  return mark;
}

export function sourceLabelKey(sourceId) {
  return BRANDS[sourceId]?.label || null;
}

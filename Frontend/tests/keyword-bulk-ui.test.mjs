import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const app = await readFile(new URL('../public/app.js', import.meta.url), 'utf8');
const start = app.indexOf('function updateKeywordBulkUi() {');
const end = app.indexOf('\nfunction renderCollectionFilters', start);
assert.notEqual(start, -1);
assert.notEqual(end, -1);

function makeUpdater({ selectedIds = [], allFiltered = false, total = 0 } = {}) {
  const selectors = [
    '#keyword-bulk-toolbar', '#keyword-selection-count', '#keyword-filter-total',
    '#keyword-select-page', '#keyword-recommend', '#keyword-bulk-action',
    '#keyword-bulk-target', '#keyword-bulk-apply',
  ];
  const elements = Object.fromEntries(selectors.map((selector) => [selector, {
    hidden: false,
    disabled: false,
    textContent: 'previous',
  }]));
  const state = {
    persistedDatasetAvailable: true,
    selectAllFiltered: allFiltered,
    latestKeywordTotal: total,
    selectedKeywordIds: new Set(selectedIds),
  };
  const update = new Function('$', 'state', 't', 'number',
    `${app.slice(start, end)}\nreturn updateKeywordBulkUi;`)(
    (selector) => elements[selector],
    state,
    (key, values) => `${key}:${values.count}`,
    String,
  );
  return { elements, state, update };
}

test('keyword bulk actions and zero selection count stay hidden before selection', () => {
  const { elements, update } = makeUpdater();
  update();

  assert.equal(elements['#keyword-bulk-toolbar'].hidden, false);
  assert.equal(elements['#keyword-select-page'].hidden, false);
  assert.equal(elements['#keyword-selection-count'].hidden, true);
  assert.equal(elements['#keyword-selection-count'].textContent, '');
  for (const selector of ['#keyword-recommend', '#keyword-bulk-action', '#keyword-bulk-target', '#keyword-bulk-apply']) {
    assert.equal(elements[selector].hidden, true, `${selector} should be hidden`);
  }
});

test('keyword bulk actions appear for selected rows and hide again after selection clears', () => {
  const { elements, state, update } = makeUpdater({ selectedIds: ['keyword-1'] });
  update();
  assert.equal(elements['#keyword-selection-count'].hidden, false);
  assert.equal(elements['#keyword-selection-count'].textContent, 'dataset.selected:1');
  assert.equal(elements['#keyword-bulk-apply'].hidden, false);

  state.selectedKeywordIds.clear();
  update();
  assert.equal(elements['#keyword-selection-count'].hidden, true);
  assert.equal(elements['#keyword-bulk-apply'].hidden, true);
});

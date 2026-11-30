import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const htmlUrl = new URL('../public/index.html', import.meta.url);
const appUrl = new URL('../public/app.js', import.meta.url);
const keywordUrl = new URL('../public/modules/keyword-workbench.js', import.meta.url);
const researchUrl = new URL('../public/modules/research-workspace.js', import.meta.url);

test('saved keyword and Collection details link to Research with durable IDs', async () => {
  const [app, keyword, html] = await Promise.all([
    readFile(appUrl, 'utf8'),
    readFile(keywordUrl, 'utf8'),
    readFile(htmlUrl, 'utf8'),
  ]);
  assert.match(app, /research\.href = `\/research\?keyword_id=\$\{encodeURIComponent\(detail\.id\)\}`/);
  assert.match(app, /research\.dataset\.deepRoute = 'true'/);
  assert.match(app, /research\.addEventListener\('click', \(\) => \$\('#detail-dialog'\)\.close\(\)\)/);
  assert.match(keyword, /`\/research\?keyword_id=\$\{encodeURIComponent\(id\)\}`/);
  assert.match(keyword, /`\/research\?collection_id=\$\{encodeURIComponent\(state\.collectionId\)\}`/);
  assert.match(keyword, /anchor\.href = `\/collections\/\$\{encodeURIComponent\(membership\.id\)\}`/);
  assert.match(keyword, /anchor\.dataset\.deepRoute = 'true'/);
  assert.match(html, /id="research-link-context"[^>]*role="status"[^>]*aria-live="polite"/);
});

test('Research resolves a linked saved keyword and carries Collection context only on create', async () => {
  const research = await readFile(researchUrl, 'utf8');
  assert.match(research, /params\.get\('keyword_id'\)/);
  assert.match(research, /params\.get\('collection_id'\)/);
  assert.match(research, /collectionId\.length <= 128[\s\S]*?\^\[A-Za-z0-9\._:-\]\+\$/);
  assert.match(research, /getJson\(`\/api\/v1\/collections\/keywords\/\$\{encodeURIComponent\(keywordId\)\}`/);
  assert.match(research, /const resolvedId = item\?\.keyword_id \|\| item\?\.id/);
  assert.match(research, /prefillResearchSubject\(item\)/);
  const saveStart = research.indexOf('async function saveResearchRecord(event)');
  const saveEnd = research.indexOf("\n  $('#research-form').addEventListener", saveStart);
  const save = research.slice(saveStart, saveEnd);
  assert.match(save, /if\(editId\)delete payload\.keyword_id/);
  assert.match(save, /else if\(state\.prefillCollectionIds\.length\)payload\.collection_ids=/);
  const loadStart = research.indexOf('async function loadResearchWorkspace()');
  const loadEnd = research.indexOf('\nfunction renderResearchKeywords', loadStart);
  assert.doesNotMatch(research.slice(loadStart, loadEnd), /requestJson\(/);
  assert.match(save, /requestJson\(editId\?/);
});

test('saved Research reverse links preserve Product and Keyword identifiers', async () => {
  const research = await readFile(researchUrl, 'utf8');
  assert.match(research, /product\.href=.*?idea_id=.*?product\.dataset\.deepRoute='true'/);
  assert.match(research, /keyword\.href=.*?keyword_id=.*?&q=.*?encodeURIComponent\(item\.keyword \|\| ''\).*?keyword\.dataset\.deepRoute='true'/);
});

test('saved Research can be deleted after explicit confirmation', async () => {
  const research = await readFile(researchUrl, 'utf8');
  assert.match(research, /window\.confirm\(t\('research\.delete-confirm'/);
  assert.match(research, /requestJson\('\/api\/v1\/research\/'.*method:'DELETE'/);
});

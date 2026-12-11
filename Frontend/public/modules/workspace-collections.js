import { WorkspaceError, commitWorkspaceRecords, queryWorkspaceRecords } from './workspace-storage.js';
import { getLocale, t } from './i18n.js';

const PAGE_SIZE = 25;
const MAX_LOCAL_RECORDS = 5000;
const $ = (selector, root = document) => root.querySelector(selector);
const node = (tag, text = '', className = '') => {
  const item = document.createElement(tag);
  if (text !== '') item.textContent = String(text);
  if (className) item.className = className;
  return item;
};
const label = (key, fallback) => t(key) === key ? fallback : t(key);

async function allRecords(root, type) {
  const items = [];
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, { type, limit: 500, after_id });
    items.push(...page.items);
    if (items.length > MAX_LOCAL_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
    after_id = page.next_after_id;
  } while (after_id !== null);
  return items;
}

async function write(root, { puts = [], deletes = [] }) {
  const operation_id = globalThis.crypto?.randomUUID?.().replaceAll('-', '');
  if (!operation_id) throw new WorkspaceError('CRYPTO_UNAVAILABLE');
  const result = await commitWorkspaceRecords(root, { puts, deletes, operation_id });
  if (!result.readback_verified) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  return result;
}

export async function readWorkspaceCollections(root) {
  const [collections, memberships, keywords] = await Promise.all([
    allRecords(root, 'collection'),
    allRecords(root, 'collection_membership'),
    allRecords(root, 'keyword'),
  ]);
  return { collections, memberships, keywords };
}

export async function createWorkspaceCollection(root, { name, description = '' }) {
  const normalizedName = String(name || '').trim();
  if (!normalizedName || normalizedName.length > 120 || String(description).length > 2000) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_INVALID');
  }
  const collections = await allRecords(root, 'collection');
  if (collections.some(item => item.name?.trim().toLocaleLowerCase() === normalizedName.toLocaleLowerCase())) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_NAME_EXISTS');
  }
  const record = {
    type: 'collection', id: `collection-${crypto.randomUUID()}`,
    name: normalizedName, description: String(description).trim(), created_at: new Date().toISOString(),
  };
  const committed = await write(root, { puts: [record] });
  return { record, committed };
}

export async function updateWorkspaceCollection(root, id, updates) {
  const current = (await allRecords(root, 'collection')).find(item => item.id === id);
  if (!current) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const name = updates?.name === undefined ? current.name : String(updates.name).trim();
  const description = updates?.description === undefined ? current.description : String(updates.description).trim();
  if (!name || name.length > 120 || description.length > 2000) throw new WorkspaceError('WORKSPACE_COLLECTION_INVALID');
  const duplicate = (await allRecords(root, 'collection')).some(item => item.id !== id
    && item.name?.trim().toLocaleLowerCase() === name.toLocaleLowerCase());
  if (duplicate) throw new WorkspaceError('WORKSPACE_COLLECTION_NAME_EXISTS');
  const record = { ...current, name, description, updated_at: new Date().toISOString() };
  const committed = await write(root, { puts: [record] });
  return { record, committed };
}

export async function setWorkspaceMembership(root, collectionId, keywordId, included = true) {
  const { collections, memberships, keywords } = await readWorkspaceCollections(root);
  if (!collections.some(item => item.id === collectionId)) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  if (!keywords.some(item => item.id === keywordId)) throw new WorkspaceError('WORKSPACE_KEYWORD_NOT_FOUND');
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${collectionId}\n${keywordId}`));
  const id = `membership-${[...new Uint8Array(digest)].slice(0, 24)
    .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
  const exists = memberships.some(item => item.id === id);
  if (included && !exists) {
    const record = { type: 'collection_membership', id, collection_id: collectionId,
      keyword_id: keywordId, added_at: new Date().toISOString() };
    return write(root, { puts: [record] });
  }
  if (!included && exists) return write(root, { deletes: [{ type: 'collection_membership', id }] });
  return { unchanged: true, readback_verified: true };
}

export async function deleteWorkspaceCollection(root, id) {
  const { collections, memberships } = await readWorkspaceCollections(root);
  if (!collections.some(item => item.id === id)) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const linked = memberships.filter(item => item.collection_id === id)
    .map(item => ({ type: 'collection_membership', id: item.id }));
  let last = null;
  for (let offset = 0; offset < linked.length; offset += 1000) {
    last = await write(root, { deletes: linked.slice(offset, offset + 1000) });
  }
  last = await write(root, { deletes: [{ type: 'collection', id }] });
  return last;
}

export function initializeWorkspaceCollections(rootElement, getWorkspace) {
  const state = { collections: [], memberships: [], keywords: [], selectedId: '', query: '', page: 0, sequence: 0 };
  const root = rootElement || $('#workbench-root');

  async function refresh() {
    const sequence = ++state.sequence;
    const workspace = getWorkspace();
    if (!workspace || !root) return [];
    try {
      const data = await readWorkspaceCollections(workspace.root);
      if (sequence !== state.sequence) return state.collections;
      state.collections = data.collections;
      state.memberships = data.memberships;
      state.keywords = data.keywords;
      if (!state.collections.some(item => item.id === state.selectedId)) state.selectedId = state.collections[0]?.id || '';
      render();
    } catch (error) {
      root.replaceChildren(node('p', label(`workspace.error.${error.code || 'UNKNOWN'}`, error.message), 'notice notice--error'));
    }
    return state.collections;
  }

  function render() {
    root.replaceChildren();
    const heading = node('h1', label('workspace.collections.title', 'Collections · local workspace'));
    const description = node('p', label('workspace.collections.description',
      'Collections and keyword memberships are saved in the selected folder. Source evidence stays attached to keyword records.'));
    const status = node('p', '', 'notice notice--info'); status.id = 'workspace-collections-status'; status.setAttribute('role', 'status');
    const form = node('form', '', 'workspace-collection-form');
    const name = node('input'); name.name = 'name'; name.required = true; name.maxLength = 120;
    name.setAttribute('aria-label', label('workspace.collections.name', 'Collection name'));
    const detail = node('input'); detail.name = 'description'; detail.maxLength = 2000;
    detail.setAttribute('aria-label', label('workspace.collections.description-field', 'Description'));
    const create = node('button', label('workspace.collections.create', 'Create Collection'), 'button button-primary');
    create.type = 'submit'; form.append(name, detail, create);
    form.addEventListener('submit', async event => {
      event.preventDefault(); create.disabled = true;
      try {
        const result = await createWorkspaceCollection(getWorkspace().root, { name: name.value, description: detail.value });
        state.selectedId = result.record.id; name.value = ''; detail.value = '';
        status.textContent = label('workspace.collections.saved', 'Collection saved and read back from the workspace.');
        await refresh();
      } catch (error) { status.textContent = label(`workspace.error.${error.code || 'UNKNOWN'}`, error.message); }
      finally { create.disabled = false; }
    });

    const collectionSelect = node('select'); collectionSelect.setAttribute('aria-label', label('workspace.collections.select', 'Active Collection'));
    collectionSelect.append(new Option(label('workspace.collections.choose', 'Choose Collection'), ''));
    for (const item of [...state.collections].sort((a, b) => a.name.localeCompare(b.name))) {
      collectionSelect.append(new Option(item.name, item.id));
    }
    collectionSelect.value = state.selectedId;
    collectionSelect.addEventListener('change', () => { state.selectedId = collectionSelect.value; state.page = 0; render(); });
    const collectionActions = node('div', '', 'workspace-collection-actions');
    if (state.selectedId) {
      const selected = state.collections.find(item => item.id === state.selectedId);
      const editName = node('input'); editName.value = selected?.name || ''; editName.maxLength = 120;
      editName.setAttribute('aria-label', label('workspace.collections.rename', 'Collection name'));
      const editDescription = node('input'); editDescription.value = selected?.description || ''; editDescription.maxLength = 2000;
      editDescription.setAttribute('aria-label', label('workspace.collections.edit-description', 'Collection description'));
      const save = node('button', label('workspace.collections.save', 'Save changes'), 'button button-secondary');
      save.type = 'button'; save.addEventListener('click', async () => {
        try { await updateWorkspaceCollection(getWorkspace().root, state.selectedId, { name: editName.value, description: editDescription.value }); await refresh(); }
        catch (error) { status.textContent = label(`workspace.error.${error.code || 'UNKNOWN'}`, error.message); }
      });
      const remove = node('button', label('workspace.collections.delete', 'Delete Collection'), 'button button-secondary');
      remove.type = 'button'; remove.addEventListener('click', async () => {
        try { await deleteWorkspaceCollection(getWorkspace().root, state.selectedId); state.selectedId = ''; await refresh(); }
        catch (error) { status.textContent = label(`workspace.error.${error.code || 'UNKNOWN'}`, error.message); }
      });
      collectionActions.append(editName, editDescription, save, remove);
    }

    const search = node('input'); search.type = 'search'; search.maxLength = 120; search.value = state.query;
    search.placeholder = label('keywords.search-placeholder', 'Search keywords');
    search.setAttribute('aria-label', label('keywords.search-label', 'Search keywords'));
    search.addEventListener('input', () => { state.query = search.value.trim(); state.page = 0; render(); });
    const currentMembers = new Set(state.memberships.filter(item => item.collection_id === state.selectedId).map(item => item.keyword_id));
    const filtered = state.keywords.filter(item => String(item.keyword || '').toLocaleLowerCase().includes(state.query.toLocaleLowerCase()));
    const page = filtered.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE);
    const list = node('div', '', 'workspace-keyword-list');
    for (const keyword of page) {
      const row = node('label', '', 'workspace-keyword-row');
      const checkbox = node('input'); checkbox.type = 'checkbox'; checkbox.checked = currentMembers.has(keyword.id); checkbox.disabled = !state.selectedId;
      checkbox.addEventListener('change', async () => {
        checkbox.disabled = true;
        try { await setWorkspaceMembership(getWorkspace().root, state.selectedId, keyword.id, checkbox.checked); await refresh(); }
        catch (error) { checkbox.checked = !checkbox.checked; checkbox.disabled = false; status.textContent = label(`workspace.error.${error.code || 'UNKNOWN'}`, error.message); }
      });
      const text = node('span', keyword.keyword || keyword.id);
      const provenance = [keyword.source_id, keyword.observation_date || keyword.date].filter(Boolean).join(' · ');
      row.append(checkbox, text);
      if (provenance) row.append(node('small', provenance));
      list.append(row);
    }
    if (!page.length) list.append(node('p', state.keywords.length
      ? label('workspace.collections.no-match', 'No keywords match this search.')
      : label('workspace.collections.no-keywords', 'Import keyword records to this workspace first.')));
    const paging = node('div', '', 'workspace-collection-paging');
    const prev = node('button', label('common.previous', 'Previous'), 'button button-secondary'); prev.type = 'button'; prev.disabled = state.page === 0;
    prev.addEventListener('click', () => { state.page -= 1; render(); });
    const next = node('button', label('common.next', 'Next'), 'button button-secondary'); next.type = 'button'; next.disabled = (state.page + 1) * PAGE_SIZE >= filtered.length;
    next.addEventListener('click', () => { state.page += 1; render(); });
    const count = node('span', t('workspace.collections.count', { count: filtered.length }));
    paging.append(prev, count, next);
    root.append(heading, description, status, form, collectionSelect, collectionActions, search, list, paging);
  }

  document.addEventListener('trendscout:locale', () => { if (getWorkspace()) render(); });
  return { refresh, items: () => state.collections };
}

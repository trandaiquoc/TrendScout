import { WorkspaceError, createWorkspace, openWorkspace } from './workspace-storage.js';
import { getConfiguredWorkspaceRoot, saveConfiguredWorkspacePath } from './workspace-local-filesystem.js';
import { exportWorkspaceRecords, importWorkspaceRecords, parseWorkspaceImport } from './workspace-transfer.js';
import { importOfficialYoutubeTrendsCsv, looksLikeOfficialYoutubeTrendsCsv } from './workspace-youtube-import.js';
import { fetchSourcesIntoWorkspace } from './workspace-fetch.js';
import { requestJson } from './api.js';
import { getLocale, t } from './i18n.js';

let activeWorkspace = null;
let pendingYoutubeFile = null;
let workspaceFetchAvailable = false;

function workspaceRecoveryBlocked(workspace) {
  return Boolean(workspace?.recovery?.invalid_generations?.length
    || workspace?.recovery?.integrity_error);
}

function render(status, error = false) {
  const node = document.querySelector('#workspace-status');
  if (!node) return;
  const hasWorkspace = Boolean(activeWorkspace);
  const importButton = document.querySelector('#workspace-import');
  const exportButton = document.querySelector('#workspace-export');
  const fetchButton = document.querySelector('#workspace-fetch-wikimedia');
  if (importButton) importButton.disabled = !hasWorkspace;
  if (exportButton) exportButton.disabled = !hasWorkspace;
  if (fetchButton) fetchButton.disabled = !hasWorkspace || !workspaceFetchAvailable
    || workspaceRecoveryBlocked(activeWorkspace);
  const connection = document.querySelector('#settings-workspace-connection');
  if (connection) connection.textContent = hasWorkspace ? t('workspace.connected') : t('workspace.disconnected');
  node.textContent = status;
  node.classList.toggle('workspace-status--error', error);
  document.dispatchEvent(new CustomEvent('trendscout:workspace', {
    detail: { active: Boolean(activeWorkspace), workspace: activeWorkspace },
  }));
  const workspaceName = document.querySelector('#workspace-settings-name');
  const workspaceId = document.querySelector('#workspace-settings-id');
  if (workspaceName) workspaceName.textContent = activeWorkspace?.name || t('workspace.disconnected');
  if (workspaceId) workspaceId.textContent = activeWorkspace?.workspace_id || '—';
}

function localizedError(error) {
  const code = error?.code || error?.body?.detail?.code || error?.body?.code || 'UNKNOWN';
  const key = `workspace.error.${code}`;
  const message = t(key);
  return message === key ? t('workspace.error.UNKNOWN') : message;
}

export function workspaceRecoveryDetails(recovery) {
  const details = [
    ...recovery.invalid_generations.map(item => `${item.generation_id} (${item.code})`),
    ...recovery.uncommitted_generations.map(id => `${id} (uncommitted)`),
    ...(recovery.integrity_error ? [`workspace (${recovery.integrity_error})`] : []),
  ];
  const visibleDetails = details.slice(0, 4);
  if (details.length > visibleDetails.length) visibleDetails.push(`+${details.length - visibleDetails.length} more`);
  return visibleDetails.join('; ');
}

function renderCurrent() {
  if (!activeWorkspace) {
    render(t('workspace.status-empty'));
    return;
  }
  const recoveryCount = activeWorkspace.recovery.invalid_generations.length
    + Number(Boolean(activeWorkspace.recovery.integrity_error));
  const stagedCount = activeWorkspace.recovery.uncommitted_generations.length;
  if (recoveryCount || stagedCount) {
    render(t('workspace.status-recovery', {
      name: activeWorkspace.name,
      invalid: recoveryCount,
      staged: stagedCount,
      details: workspaceRecoveryDetails(activeWorkspace.recovery),
    }), true);
    return;
  }
  render(t('workspace.status-active', {
    name: activeWorkspace.name,
    generations: activeWorkspace.generation_count,
  }));
}

export function currentWorkspace() { return activeWorkspace; }

export async function refreshCurrentWorkspace() {
  if (!activeWorkspace) return null;
  activeWorkspace = await openWorkspace(activeWorkspace.root);
  renderCurrent();
  return activeWorkspace;
}

export function initializeWorkspaceManager() {
  const importButton = document.querySelector('#workspace-import');
  const exportButton = document.querySelector('#workspace-export');
  const fileInput = document.querySelector('#workspace-import-file');
  const youtubeImportForm = document.querySelector('#workspace-youtube-import-form');
  const youtubeImportDialog = document.querySelector('#workspace-youtube-import-dialog');
  const fetchButton = document.querySelector('#workspace-fetch-wikimedia');
  const settingsForm = document.querySelector('#settings-workspace-form');
  const pathInput = document.querySelector('#settings-workspace-path');
  const configStatus = document.querySelector('#settings-workspace-status');
  const configFeedback = document.querySelector('#settings-workspace-feedback');

  // The local backend owns filesystem access and persists this setting outside the repo.
  void (async () => {
    try {
      const { root, config } = await getConfiguredWorkspaceRoot();
      if (pathInput) pathInput.value = config.path;
      activeWorkspace = config.status === 'NOT_INITIALIZED'
        ? await createWorkspace(root) : await openWorkspace(root);
      renderCurrent();
      // The router may still be restoring its initial route during app boot.
      window.setTimeout(() => document.dispatchEvent(new CustomEvent('trendscout:workspace')), 250);
      if (configStatus) configStatus.textContent = config.status === 'NOT_INITIALIZED'
        ? t('workspace.initialized') : t('workspace.connected');
    } catch (error) {
      render(localizedError(error), true);
      if (configStatus) configStatus.textContent = t('workspace.disconnected');
    }
  })();

  requestJson('/api/v1/local-workspace/capabilities', { locale: getLocale(), timeoutMs: 5000 })
    .then(result => {
      workspaceFetchAvailable = result?.fetch?.available === true
        && result.storage === 'LOCAL_BACKEND_FILESYSTEM'
        && result.database_dependency === 'NONE';
      if (activeWorkspace) renderCurrent();
    }).catch(() => { workspaceFetchAvailable = false; if (activeWorkspace) renderCurrent(); });

  settingsForm?.addEventListener('submit', async event => {
    event.preventDefault();
    const submit = settingsForm.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      const config = await saveConfiguredWorkspacePath(pathInput.value);
      const { root } = await getConfiguredWorkspaceRoot();
      activeWorkspace = config.status === 'NOT_INITIALIZED'
        ? await createWorkspace(root) : await openWorkspace(root);
      renderCurrent();
      if (configStatus) configStatus.textContent = t('workspace.connected');
      if (configFeedback) configFeedback.textContent = t('workspace.settings-saved');
    } catch (error) {
      if (configStatus) configStatus.textContent = t('workspace.disconnected');
      if (configFeedback) configFeedback.textContent = localizedError(error);
      render(localizedError(error), true);
    } finally { submit.disabled = false; }
  });

  importButton.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', async () => {
    const file = fileInput.files?.[0];
    if (!file || !activeWorkspace) return;
    importButton.disabled = true;
    try {
      let result;
      const csvText = file.name.toLowerCase().endsWith('.csv') ? await file.text() : '';
      if (csvText && looksLikeOfficialYoutubeTrendsCsv(csvText)) {
        pendingYoutubeFile = file;
        youtubeImportDialog?.showModal();
        return;
      }
      const parsed = await parseWorkspaceImport(file);
      result = await importWorkspaceRecords(activeWorkspace.root, parsed);
      activeWorkspace = await openWorkspace(activeWorkspace.root);
      render(t('workspace.import-complete', {
        imported: result.imported_count, unchanged: result.unchanged_count,
      }));
    } catch (error) {
      const report = error?.import_report;
      render(report
        ? t('workspace.import-partial', { imported: report.imported_count, code: report.error_code })
        : localizedError(error), true);
    } finally {
      fileInput.value = '';
      importButton.disabled = !activeWorkspace;
    }
  });

  youtubeImportForm?.addEventListener('submit', async event => {
    event.preventDefault();
    if (!pendingYoutubeFile || !activeWorkspace) return;
    const file = pendingYoutubeFile;
    const submit = document.querySelector('#workspace-youtube-import-confirm');
    submit.disabled = true;
    try {
      const parsed = await importOfficialYoutubeTrendsCsv(activeWorkspace.root, file, {
        period_start: document.querySelector('#workspace-youtube-start').value,
        period_end: document.querySelector('#workspace-youtube-end').value,
        language_scope: document.querySelector('#workspace-youtube-language').value,
      }, { locale: getLocale() });
      activeWorkspace = await openWorkspace(activeWorkspace.root);
      youtubeImportDialog.close(); pendingYoutubeFile = null;
      render(t('workspace.youtube-import-complete', { count: parsed.parsed.query_count,
        top: parsed.parsed.top_row_count, rising: parsed.parsed.rising_row_count }));
    } catch (error) { render(localizedError(error), true); }
    finally { submit.disabled = false; }
  });

  exportButton.addEventListener('click', async () => {
    if (!activeWorkspace) return;
    exportButton.disabled = true;
    try {
      const selectedFormat = document.querySelector('#workspace-export-format').value;
      const collectionExport = selectedFormat === 'ZIP_COLLECTION';
      const format = collectionExport ? 'ZIP' : selectedFormat;
      const collectionId = collectionExport && location.pathname.split('/')[1] === 'collections'
        ? document.querySelector('#workbench-root')?.dataset.selectedCollectionId : null;
      if (collectionExport && !collectionId) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
      const result = await exportWorkspaceRecords(activeWorkspace.root, { format, collectionId });
      const body = result.bytes || result.text;
      const blob = new Blob([body], { type: result.media_type || 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      const suffix = collectionExport ? '-collection' : format === 'ZIP' ? '-backup' : '-records';
      link.download = `${activeWorkspace.name.replace(/[^A-Za-z0-9._-]/g, '_')}${suffix}.${result.extension}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      render(t(collectionExport ? 'workspace.collection-export-complete'
        : format === 'ZIP' ? 'workspace.backup-complete' : 'workspace.export-complete', {
        count: result.records_count, format,
      }));
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      exportButton.disabled = !activeWorkspace;
    }
  });

  fetchButton?.addEventListener('click', async () => {
    if (!activeWorkspace) return;
    fetchButton.disabled = true;
    try {
      const result = await fetchSourcesIntoWorkspace(activeWorkspace.root, { locale: getLocale() });
      activeWorkspace = await openWorkspace(activeWorkspace.root);
      render(t('workspace.fetch-complete', {
        summary: `${result.status} · ${result.stored_record_count} ${t('workspace.fetch-keyword-count')}`,
        mode: result.data_mode,
      }), result.status === 'FAILED' || result.status === 'PARTIAL');
    } catch (error) { render(localizedError(error), true); }
    finally { fetchButton.disabled = !activeWorkspace || !workspaceFetchAvailable
      || workspaceRecoveryBlocked(activeWorkspace); }
  });

  document.addEventListener('trendscout:locale', renderCurrent);
  renderCurrent();
}

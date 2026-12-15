import { createWorkspace, openWorkspace, pickWorkspaceDirectory, requestWorkspacePermission, workspaceCapabilities } from './workspace-storage.js';
import { exportWorkspaceRecords, importWorkspaceRecords, parseWorkspaceImport } from './workspace-transfer.js';
import { replayWorkspaceV5 } from './workspace-v5.js';
import { fetchSourcesIntoWorkspace } from './workspace-fetch.js';
import { importOfficialYoutubeTrendsCsv, looksLikeOfficialYoutubeTrendsCsv } from './workspace-youtube-import.js';
import { requestJson } from './api.js';
import { getLocale, t } from './i18n.js';

let activeWorkspace = null;
let suspendedWorkspace = null;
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
  const youtubeScope = document.querySelector('#workspace-youtube-scope');
  const v5Fields = document.querySelector('#workspace-v5-fields');
  const fetchButton = document.querySelector('#workspace-fetch-wikimedia');
  const permissionButton = document.querySelector('#workspace-permission-regrant');
  if (importButton) importButton.disabled = !hasWorkspace;
  if (exportButton) exportButton.disabled = !hasWorkspace;
  if (youtubeScope) youtubeScope.disabled = !hasWorkspace;
  if (v5Fields) v5Fields.disabled = !hasWorkspace || workspaceRecoveryBlocked(activeWorkspace);
  if (fetchButton) fetchButton.disabled = !hasWorkspace || !workspaceFetchAvailable
    || workspaceRecoveryBlocked(activeWorkspace);
  if (permissionButton) permissionButton.hidden = !suspendedWorkspace;
  node.textContent = status;
  node.classList.toggle('workspace-status--error', error);
  document.dispatchEvent(new CustomEvent('trendscout:workspace', {
    detail: { active: Boolean(activeWorkspace), workspace: activeWorkspace },
  }));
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
  const createButton = document.querySelector('#workspace-create');
  const openButton = document.querySelector('#workspace-open');
  const importButton = document.querySelector('#workspace-import');
  const exportButton = document.querySelector('#workspace-export');
  const fileInput = document.querySelector('#workspace-import-file');
  const v5Form = document.querySelector('#workspace-v5-form');
  const fetchButton = document.querySelector('#workspace-fetch-wikimedia');
  const capabilities = workspaceCapabilities();
  if (!capabilities.persistent_local_workspace) {
    createButton.disabled = true;
    openButton.disabled = true;
    importButton.disabled = true;
    exportButton.disabled = true;
    if (fetchButton) fetchButton.disabled = true;
    render(t('workspace.unsupported'));
    return;
  }

  requestJson('/api/v1/local-workspace/capabilities', { locale: getLocale(), timeoutMs: 5000 })
    .then(result => {
      workspaceFetchAvailable = result?.fetch?.available === true
        && result.storage === 'BROWSER_FILE_WORKSPACE'
        && result.database_dependency === 'NONE';
      if (activeWorkspace) renderCurrent();
    })
    .catch(() => {
      workspaceFetchAvailable = false;
      if (activeWorkspace) renderCurrent();
    });

  createButton.addEventListener('click', async () => {
    createButton.disabled = true;
    try {
      const root = await pickWorkspaceDirectory({ mode: 'readwrite' });
      const workspace = await createWorkspace(root);
      activeWorkspace = workspace;
      suspendedWorkspace = null;
      renderCurrent();
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      createButton.disabled = false;
    }
  });

  openButton.addEventListener('click', async () => {
    openButton.disabled = true;
    try {
      const root = await pickWorkspaceDirectory({ mode: 'readwrite' });
      const workspace = await openWorkspace(root);
      activeWorkspace = workspace;
      suspendedWorkspace = null;
      renderCurrent();
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      openButton.disabled = false;
    }
  });

  document.querySelector('#workspace-permission-regrant')?.addEventListener('click', async (event) => {
    const button = event.currentTarget;
    if (!suspendedWorkspace) return;
    button.disabled = true;
    try {
      await requestWorkspacePermission(suspendedWorkspace.root, 'readwrite');
      activeWorkspace = await openWorkspace(suspendedWorkspace.root);
      suspendedWorkspace = null;
      renderCurrent();
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      button.disabled = !suspendedWorkspace;
    }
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
        const language_scope = document.querySelector('#workspace-youtube-language').value;
        const parsed = await importOfficialYoutubeTrendsCsv(activeWorkspace.root, file, {
          period_start: document.querySelector('#workspace-youtube-start').value,
          period_end: document.querySelector('#workspace-youtube-end').value,
          language_scope,
        }, { locale: getLocale() });
        result = parsed.persisted;
        activeWorkspace = await openWorkspace(activeWorkspace.root);
        render(t('workspace.youtube-import-complete', {
          count: parsed.parsed.query_count,
          top: parsed.parsed.top_row_count,
          rising: parsed.parsed.rising_row_count,
        }));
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

  exportButton.addEventListener('click', async () => {
    if (!activeWorkspace) return;
    exportButton.disabled = true;
    try {
      const format = document.querySelector('#workspace-export-format').value;
      const result = await exportWorkspaceRecords(activeWorkspace.root, { format });
      const body = result.bytes || result.text;
      const blob = new Blob([body], { type: result.media_type || 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      const suffix = format === 'ZIP' ? '-backup' : '-records';
      link.download = `${activeWorkspace.name.replace(/[^A-Za-z0-9._-]/g, '_')}${suffix}.${result.extension}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      render(t(format === 'ZIP' ? 'workspace.backup-complete' : 'workspace.export-complete', {
        count: result.records_count, format,
      }));
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      exportButton.disabled = !activeWorkspace;
    }
  });

  if (fetchButton) fetchButton.addEventListener('click', async () => {
    if (!activeWorkspace) return;
    fetchButton.disabled = true;
    try {
      const result = await fetchSourcesIntoWorkspace(activeWorkspace.root, { locale: getLocale() });
      activeWorkspace = await openWorkspace(activeWorkspace.root);
      const summary = `${result.status} · ${result.stored_record_count} ${t('workspace.fetch-keyword-count')}`;
      render(t('workspace.fetch-complete', {
        summary, mode: result.data_mode,
      }), result.status === 'FAILED' || result.status === 'PARTIAL');
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      fetchButton.disabled = !activeWorkspace || !workspaceFetchAvailable
        || workspaceRecoveryBlocked(activeWorkspace);
    }
  });

  v5Form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!activeWorkspace || !v5Form.reportValidity()) return;
    const submitButton = document.querySelector('#workspace-v5-run');
    const formData = new FormData(v5Form);
    const scope = {
      keyword: String(formData.get('keyword') || ''),
      source_id: String(formData.get('source_id') || ''),
      metric: String(formData.get('metric') || ''),
      unit: String(formData.get('unit') || ''),
      analysis_date: String(formData.get('analysis_date') || ''),
      top_list_censored: formData.has('top_list_censored'),
    };
    submitButton.disabled = true;
    try {
      const result = await replayWorkspaceV5(activeWorkspace.root, scope, { locale: getLocale() });
      activeWorkspace = await openWorkspace(activeWorkspace.root);
      render(t('workspace.v5.complete', {
        version: result.computation.algorithm_version,
        status: result.computation.result.status || 'UNKNOWN',
        state: result.computation.result.state || '—',
        generation: result.persisted.generation_id,
      }));
    } catch (error) {
      render(localizedError(error), true);
    } finally {
      submitButton.disabled = false;
    }
  });

  document.addEventListener('trendscout:locale', renderCurrent);
  window.addEventListener('focus', async () => {
    if (!activeWorkspace) return;
    try {
      const permission = await activeWorkspace.root.queryPermission?.({ mode: 'readwrite' });
      if (permission && permission !== 'granted') {
        suspendedWorkspace = activeWorkspace;
        activeWorkspace = null;
        render(t('workspace.permission-revoked'), true);
      }
    } catch (_) {
      suspendedWorkspace = activeWorkspace;
      activeWorkspace = null;
      render(t('workspace.permission-revoked'), true);
    }
  });
  renderCurrent();
}

import { WorkspaceError } from './workspace-storage.js';
import { requestBinary, requestJson } from './api.js';

const BASE = '/api/v1/local-workspace/storage';
const ensuredDirectories = new Set();

async function request(path, options = {}) {
  try {
    if (options.binary) {
      return await requestBinary(`${BASE}${path}`, { method: options.method || 'GET',
        body: options.body, responseType: 'arrayBuffer', headers: options.headers });
    }
    return await requestJson(`${BASE}${path}`, { method: options.method || 'GET',
      body: options.body, headers: options.headers });
  } catch (error) {
    const code = error?.body?.detail?.code || error?.body?.code || error?.code || 'WORKSPACE_BACKEND_UNAVAILABLE';
    throw new WorkspaceError(code, error?.message || code);
  }
}

function url(path, query = {}) {
  const params = new URLSearchParams(query);
  return `${path}?${params.toString()}`;
}

class LocalFileHandle {
  constructor(path, name) { this.path = path; this.name = name; this.kind = 'file'; }
  async getFile() {
    let bytes;
    try { bytes = await request(url('/file', { path: this.path }), { binary: true }); }
    catch (error) {
      if (error.code === 'WORKSPACE_ENTRY_NOT_FOUND') throw new DOMException('File not found', 'NotFoundError');
      throw error;
    }
    const blob = new Blob([bytes]);
    return new File([blob], this.name, { type: 'application/json' });
  }
  async createWritable() {
    let content = '';
    return {
      write: async value => { content = typeof value === 'string' ? value : value; },
      close: async () => {
        const body = typeof content === 'string' ? new TextEncoder().encode(content) : content;
        await request(url('/file', { path: this.path }), { method: 'PUT', body, binary: true });
      },
      abort: async () => { content = ''; },
    };
  }
}

class LocalDirectoryHandle {
  constructor(path, name, rootPath = path) { this.path = path; this.name = name; this.rootPath = rootPath; this.kind = 'directory'; }
  async queryPermission() { return 'granted'; }
  async requestPermission() { return 'granted'; }
  child(name) {
    if (typeof name !== 'string' || !/^[A-Za-z0-9._~-]{1,128}$/.test(name) || name === '.' || name === '..') {
      throw new WorkspaceError('WORKSPACE_PATH_INVALID');
    }
    return this.path ? `${this.path}/${name}` : name;
  }
  async *entries() {
    const result = await request(url('/entries', { path: this.path }));
    for (const item of result.entries || []) {
      yield [item.name, item.kind === 'directory'
        ? new LocalDirectoryHandle(this.child(item.name), item.name)
        : new LocalFileHandle(this.child(item.name), item.name)];
    }
  }
  async getDirectoryHandle(name, { create = false } = {}) {
    const path = this.child(name);
    const cacheKey = `${this.rootPath}\u0000${path}`;
    if (create && !ensuredDirectories.has(cacheKey)) {
      await request(url('/directory', { path }), { method: 'POST' });
      ensuredDirectories.add(cacheKey);
    }
    return new LocalDirectoryHandle(path, name, this.rootPath);
  }
  async getFileHandle(name, { create = false } = {}) {
    const path = this.child(name);
    if (create) return new LocalFileHandle(path, name);
    return new LocalFileHandle(path, name);
  }
  async readFiles(paths, byteLengths = []) {
    const records = {};
    let batch = [];
    let batchBytes = 0;
    const flush = async () => {
      if (!batch.length) return;
      const result = await request('/records', { method: 'POST', body: { paths: batch } });
      Object.assign(records, result.records || {});
      batch = [];
      batchBytes = 0;
    };
    for (let index = 0; index < paths.length; index += 1) {
      const size = Number.isInteger(byteLengths[index]) && byteLengths[index] >= 0
        ? byteLengths[index] : 256 * 1024;
      if (batch.length >= 1000 || (batch.length && batchBytes + size > 6 * 1024 * 1024)) await flush();
      batch.push(paths[index]);
      batchBytes += size;
    }
    await flush();
    return { records };
  }
}

export async function getConfiguredWorkspaceRoot() {
  const config = await request('/config');
  if (!config.path) throw new WorkspaceError('WORKSPACE_CONFIG_INVALID');
  return { root: new LocalDirectoryHandle('', config.path.split(/[\\/]/).filter(Boolean).at(-1) || 'Workspace', config.path), config };
}

export async function saveConfiguredWorkspacePath(path) {
  return request('/config', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: { path },
  });
}

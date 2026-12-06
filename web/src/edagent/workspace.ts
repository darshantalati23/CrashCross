/**
 * Opt-in copies of a workspace in this browser (IndexedDB): the uploaded file, or for a public dataset
 * only its catalogue id and version, and the descriptions needed to compute its results again.
 * API keys, AI text and computed results are never stored.
 */
import type { Filter, SessionPayload, Step } from './api';

export interface Recipe {
  roles: Record<string, string>;
  date_formats: Record<string, string>;
  cleaning?: Step[][];     // confirmed changes in order, repeated only on the same file
  source_sha256?: string;
  filters: Filter[];
  filter_mode: 'all' | 'any';
  results: Record<string, unknown>[];
}

export interface Workspace {
  id: string; filename: string; savedAt: string; recipe: Recipe;
  file?: Blob;                                  // an uploaded file
  projected?: boolean;                          // uploaded CSV contains all records of selected columns
  library?: { id: string; version: string };    // or a catalogue dataset, fetched again on resume
}

const MAX_COPIES = 5;
const MAX_RESULTS = 30; // matches the server's limit on one restore

export function recipeOf(s: SessionPayload): Recipe {
  return {
    roles: Object.fromEntries(s.overview.column_info.filter((c) => c.role_source === 'user').map((c) => [c.name, c.role ?? c.kind])),
    date_formats: s.date_formats ?? {},
    ...(s.cleaning?.batches.length ? { cleaning: s.cleaning.batches, source_sha256: s.source_sha256 } : {}),
    filters: s.scope?.filters ?? [],
    filter_mode: s.scope?.mode ?? 'all',
    results: s.results.slice(-MAX_RESULTS).map((r) => (r.kind === 'chat'
      ? { kind: 'chat', question: r.question, plan: r.template ?? r.plan }
      : { kind: 'chart', spec: r.spec, global_filters: r.global_filters ?? true })),
  };
}

function transaction<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open('edagent', 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore('workspaces', { keyPath: 'id' });
    opening.onerror = () => reject(opening.error);
    opening.onsuccess = () => {
      const db = opening.result;
      const work = db.transaction('workspaces', mode);
      const request = action(work.objectStore('workspaces'));
      work.oncomplete = () => { db.close(); resolve(request.result); };
      work.onabort = () => { db.close(); reject(work.error); };
    };
  });
}

export const listWorkspaces = async () =>
  (await transaction<Workspace[]>('readonly', (s) => s.getAll())).sort((a, b) => b.savedAt.localeCompare(a.savedAt));

export const deleteWorkspace = (id: string) => transaction('readwrite', (s) => s.delete(id));

/** Store or replace a copy, keeping only the most recent few. */
export async function saveWorkspace(workspace: Workspace) {
  await transaction('readwrite', (s) => s.put(workspace));
  for (const old of (await listWorkspaces()).slice(MAX_COPIES)) await deleteWorkspace(old.id);
}

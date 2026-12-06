/** The user's choice to keep a copy on this device, and to resume from one. */
import { useEffect, useState } from 'react';
import { HardDrive, RotateCcw, Trash2 } from 'lucide-react';
import { api, ApiError, SessionPayload } from './api';
import { formatBytes } from './ResultView';
import { recall, remember, useSessionState, useStillWanted } from './sessionState';
import { deleteWorkspace, listWorkspaces, recipeOf, saveWorkspace, Workspace } from './workspace';
import { ErrorNote, Spinner } from '../components/ui';

const when = (iso: string) => new Date(iso).toLocaleString();
const STORAGE_FAILED = 'This browser did not allow the copy to be stored or read (private windows and full storage can do this).';

/** On the upload page: copies saved here earlier. */
export function SavedWorkspaces({ onResumed }: { onResumed: (s: SessionPayload, file?: File) => void }) {
  const [saved, setSaved] = useState<Workspace[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const wanted = useStillWanted();
  const refresh = () => listWorkspaces().then(setSaved).catch(() => setSaved([]));
  useEffect(() => { void refresh(); }, []);

  const resume = async (w: Workspace) => {
    setBusy(w.id);
    setError('');
    try {
      const file = w.library ? undefined : new File([w.file!], w.filename);
      const opened = file ? await api.upload(file, undefined, w.projected) : await api.openDataset(w.library!.id, w.library!.version);
      const { skipped, ...restored } = await api.restore(opened.session_id, w.recipe);
      if (!wanted(restored)) return;
      remember(restored.session_id, 'workspace', w.id);
      onResumed({ ...restored, warning: skipped.length ? skipped.join(' ') : null }, file);
    } catch (e) {
      setError((e as ApiError).message);
      setBusy('');
    }
  };
  const remove = async (id: string) => {
    await deleteWorkspace(id).catch(() => setError(STORAGE_FAILED));
    await refresh();
  };

  if (!saved.length) return null;
  return (
    <section aria-labelledby="saved-here" className="plate space-y-3 p-5">
      <h3 id="saved-here" className="flex items-center gap-2 font-serif text-lg font-semibold text-ink">
        <HardDrive aria-hidden className="h-4 w-4 text-accent" /> Saved on this device
      </h3>
      <ul className="divide-y divide-paper-line">
        {saved.map((w) => (
          <li key={w.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
            <p className="min-w-0 break-words text-sm text-ink">
              <strong>{w.filename}</strong>
              <span className="block text-xs text-ink-soft">Saved {when(w.savedAt)} · {w.recipe.results.length} result(s) · {w.file ? formatBytes(w.file.size) : 'public dataset, loaded again on resume'}</span>
            </p>
            <div className="flex gap-2">
              <button type="button" className="btn-primary py-1.5" disabled={!!busy} onClick={() => resume(w)}>
                <RotateCcw aria-hidden className="h-4 w-4" /> Resume<span className="sr-only"> {w.filename}</span>
              </button>
              <button type="button" className="btn-secondary py-1.5" disabled={!!busy} onClick={() => remove(w.id)}>
                <Trash2 aria-hidden className="h-4 w-4" /> Delete copy<span className="sr-only"> of {w.filename}</span>
              </button>
            </div>
          </li>
        ))}
      </ul>
      {busy && <Spinner label="Loading the data and computing its saved results again…" />}
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}

/** In the session: save, update or delete a copy of the current workspace. */
export function KeepCopy({ s }: { s: SessionPayload }) {
  const file = recall<File>(s.session_id, 'upload');
  const dataset = s.source; // a public dataset is saved as a reference, not as bytes
  const [id, setId] = useSessionState<string | null>(s.session_id, 'workspace', null);
  const [savedAt, setSavedAt] = useSessionState(s.session_id, 'workspace.savedAt', '');
  const [error, setError] = useState('');

  const act = async (work: () => Promise<void>) => {
    setError('');
    try {
      await work();
    } catch {
      setError(STORAGE_FAILED);
    }
  };
  const save = () => act(async () => {
    const data = dataset ? { library: { id: dataset.id, version: dataset.version } } : { file: file! };
    const copy = { id: id ?? crypto.randomUUID(), filename: s.filename, savedAt: new Date().toISOString(), ...data,
      projected: s.details.projected === true, recipe: recipeOf(s) };
    await saveWorkspace(copy);
    setId(copy.id);
    setSavedAt(copy.savedAt);
  });
  const remove = () => act(async () => {
    await deleteWorkspace(id!);
    setId(null);
    setSavedAt('');
  });

  return (
    <section aria-labelledby="keep-copy" className="plate space-y-3 p-5">
      <h3 id="keep-copy" className="font-serif text-xl font-semibold text-ink">Keep a copy on this device</h3>
      <p className="text-sm leading-relaxed text-ink-soft">
        Optional. Stores {dataset ? 'which public dataset and version you opened' : 'your uploaded file'}, column settings, cleaning steps,
        global filters and the descriptions of up to 30 saved results in this browser, so you can resume after the server session expires;
        cleaning is repeated on the same file and results are computed again then. Cleaned copies of the data, API keys, AI-written text and
        conversation context are not stored. Anyone using this browser profile can open the copy, so avoid this on a shared computer.
      </p>
      {file || dataset ? (
        <div className="flex flex-wrap items-center gap-2.5">
          <button type="button" className="btn-secondary" onClick={save}>
            <HardDrive aria-hidden className="h-4 w-4" /> {id ? 'Update saved copy' : 'Save a copy'}
          </button>
          {id && <button type="button" className="btn-secondary" onClick={remove}><Trash2 aria-hidden className="h-4 w-4" /> Delete saved copy</button>}
          {savedAt && <p role="status" className="text-xs text-ink-soft">Saved {when(savedAt)}. Later changes are not included until you update it.</p>}
        </div>
      ) : (
        <p className="text-sm font-medium text-ink">The original file is no longer held by this tab (it was reloaded). Upload the file again to save a copy.</p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </section>
  );
}

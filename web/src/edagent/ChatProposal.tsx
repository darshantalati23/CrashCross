/** A change proposed in Chat: the shared preview panel, or a confirmation for undo, redo and reset. */
import { useState } from 'react';
import { api, ApiError, ChatRecord, SessionPayload } from './api';
import { CleaningPreview } from './CleaningPreview';
import { useSessionState } from './sessionState';
import { ErrorNote } from '../components/ui';

type Outcome = 'applied' | 'cancelled';
const VERB = { undo: 'Undo', redo: 'Redo', reset: 'Reset to original' };

export function ChatProposal({ session, message, id, onUpdate }: {
  session: SessionPayload; message: ChatRecord; id: string; onUpdate: (next: SessionPayload) => void;
}) {
  // Whether this proposal was settled is kept with the session, so switching tabs cannot offer it twice.
  const [outcome, setOutcome] = useSessionState<Outcome | null>(session.session_id, `cleaning.outcome.${id}`, null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const notes = message.notes?.map((note) => <p key={note} className="mb-2 text-sm text-ink-soft">{note}</p>);
  const titles = message.titles ?? message.preview?.steps.map((s) => s.title) ?? [];

  if (outcome) {
    return <div className="text-sm text-ink">
      <p className="font-semibold">{outcome === 'applied' ? 'Applied to the working data.' : 'Cancelled. Nothing was changed.'}</p>
      <ul className="list-disc pl-5 text-ink-soft">{titles.map((t) => <li key={t}>{t}</li>)}</ul>
    </div>;
  }
  if (!message.action) {
    return <>
      {notes}
      <CleaningPreview session={session} onUpdate={onUpdate} onDone={setOutcome}
        proposal={{ steps: message.steps, preview: message.preview, choices: message.choices, message: message.message }} />
    </>;
  }
  const stale = message.data_version !== (session.data_version ?? 1);
  const run = async () => {
    setBusy(true);
    setError('');
    try {
      onUpdate(await api.history(session.session_id, message.action!, message.data_version!));
      setOutcome('applied');
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2.5 text-sm">
      <p className="font-semibold text-ink">{VERB[message.action]} would {message.action === 'redo' ? 'apply again' : 'discard'}:</p>
      <ul className="list-disc pl-5 text-ink">{titles.map((t) => <li key={t}>{t}</li>)}</ul>
      {stale && <p role="status" className="font-semibold text-signal-dark">The data changed after this was proposed. Ask again.</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex gap-2">
        {!stale && <button type="button" className="btn-primary" disabled={busy} onClick={run}>{busy ? 'Working…' : VERB[message.action]}</button>}
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => setOutcome('cancelled')}>Cancel</button>
      </div>
    </div>
  );
}

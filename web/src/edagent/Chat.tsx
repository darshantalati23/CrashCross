/** The Chat tab: the conversation first, with the composer kept in reach and settings behind one button. */
import { FormEvent, useRef, useState } from 'react';
import { Bot, Send, Settings2 } from 'lucide-react';
import { api, ApiError, ChatRecord, Health, ResultsChange, SessionPayload } from './api';
import { ChatProposal } from './ChatProposal';
import { AssistanceSettings, assistanceStatus, ConsentNotice, useAssistance } from './Assistance';
import { Outdated, ResultView } from './ResultView';
import { sessionRef, useSessionState } from './sessionState';
import { Badge, Disclosure, ErrorNote, Spinner } from '../components/ui';

const FIRST_SUGGESTIONS = 4;
const DOT = { ok: 'bg-ok', warn: 'bg-signal', neutral: 'bg-ink-faint' };

function Explanation({ text }: { text: string }) {
  // Render a small Markdown subset as React text. Labels and provider strings never become HTML.
  return <div className="space-y-2 leading-relaxed text-ink">
    {text.split(/\n\s*\n/).map((paragraph, p) => <p key={p}>
      {paragraph.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).map((part, i) => part.startsWith('**') && part.endsWith('**') && part.length > 4
        ? <strong key={i}>{part.slice(2, -2)}</strong>
        : part.startsWith('`') && part.endsWith('`') && part.length > 2
          ? <code key={i}>{part.slice(1, -1)}</code>
          : part)}
    </p>)}
  </div>;
}

const Question = ({ text }: { text: string }) =>
  <p className="ml-auto w-fit max-w-[85%] break-words rounded-2xl rounded-br-sm bg-obsidian px-3.5 py-2 text-sm font-medium text-white">{text}</p>;

interface Failure { message: string; fromProvider: boolean }

export function Chat({ session, health, onResultsChange, onUpdate }: {
  session: SessionPayload; health: Health; onResultsChange: ResultsChange; onUpdate: (next: SessionPayload) => void;
}) {
  const saved = session.results.filter((r) => r.kind === 'chat') as (ChatRecord & { id: string; created: string })[];
  // The conversation and its settings stay with the session while other tabs are open.
  const sid = session.session_id;
  const [transient, setTransient] = useSessionState<ChatRecord[]>(sid, 'chat.unsaved', []);
  const [q, setQ] = useSessionState(sid, 'chat.draft', '');
  const [asked, setAsked] = useSessionState(sid, 'chat.asking', ''); // the question being analysed, if any
  const [failure, setFailure] = useSessionState<Failure | null>(sid, 'chat.error', null);
  const [reset, setReset] = useSessionState(sid, 'chat.reset', false);
  const assistance = useAssistance(sid, health);
  const [settings, setSettings] = useState(false);
  const [more, setMore] = useState(false);
  const settingsButton = useRef<HTMLButtonElement>(null);
  const latest = useRef<HTMLDivElement>(null);
  const waiting = useRef<HTMLDivElement>(null);
  const chatRequest = sessionRef<AbortController>(sid, 'chat.request'); // a question keeps running across tabs
  const busy = asked !== '';

  const thread = [...saved.map((r) => ({ ...r, t: r.created })),
    ...transient.map((r) => ({ ...r, t: (r as ChatRecord & { _t: string })._t }))]
    .sort((a, b) => a.t.localeCompare(b.t));
  const providerLabel = (id: string) => assistance.ai.providers.find((p) => p.id === id)?.label ?? id;

  const ask = async (question: string, options?: { clarificationId: string; choice: number }) => {
    if (!question.trim() || chatRequest.current) return;
    const controller = new AbortController();
    chatRequest.current = controller;
    setQ(question);
    setAsked(question.trim());
    setFailure(null);
    setMore(false);
    setTimeout(() => waiting.current?.scrollIntoView({ block: 'nearest' }), 0);
    try {
      // Every entry point shares the same consent. The server still tries local planning first.
      const { allowed, llm, interpret } = assistance;
      const res = await api.chat(session.session_id, question.trim(), allowed ? llm : undefined, {
        signal: controller.signal, allowAi: allowed, interpret: allowed && interpret, clarificationId: options?.clarificationId,
        choice: options?.choice, reset: !options?.clarificationId && reset,
      });
      if (res.type === 'answer' && res.id) {
        onResultsChange((current) => {
          const retained = new Set(res.retained_result_ids ?? current.map((r) => r.id));
          return [...current.filter((r) => retained.has(r.id) && r.id !== res.id), res as ChatRecord & { id: string; created: string }];
        });
      }
      else setTransient((t) => [...t, { ...res, _t: new Date().toISOString() } as ChatRecord]);
      if (res.type === 'answer' || res.type === 'clarify' || res.type === 'note' || res.type === 'proposal') setQ('');
      setReset(false);
      setTimeout(() => latest.current?.scrollIntoView({ block: 'start' }), 50); // a long answer is read from its top
    } catch (e) {
      const err = e as ApiError;
      const fromProvider = err.code.startsWith('ai_');
      setFailure({ fromProvider, message: err.code === 'ai_auth' && assistance.ownKey ? 'The API key you entered was rejected by the provider.' : err.message });
      if (fromProvider) assistance.refresh();
    } finally {
      chatRequest.current = null;
      setAsked('');
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    ask(q);
  };

  const suggestions = session.suggestions ?? [];
  const started = thread.length > 0 || busy;
  const status = assistanceStatus(assistance);
  const chip = (text: string) => <button key={text} type="button" className="btn-secondary px-3 py-1.5 text-left text-xs"
    disabled={busy} onClick={() => ask(text)}>{text}</button>;

  return (
    <div className="space-y-3">
      {assistance.asking && <ConsentNotice a={assistance} />}

      {!started && (
        <div className="space-y-2 py-1">
          <p className="text-sm text-ink-soft">Ask about <strong className="break-all text-ink">{session.filename}</strong>. Every figure is computed by the EDAgent server.</p>
          <div className="flex flex-wrap items-center gap-2">
            {suggestions.slice(0, more ? undefined : FIRST_SUGGESTIONS).map(chip)}
            {suggestions.length > FIRST_SUGGESTIONS && <button type="button" className="link text-xs" aria-expanded={more}
              onClick={() => setMore(!more)}>{more ? 'Fewer' : `${suggestions.length - FIRST_SUGGESTIONS} more`}</button>}
          </div>
        </div>
      )}

      <div role="log" aria-live="polite" aria-label="Conversation" className="space-y-4">
        {thread.map((m, i) => (
          <div key={(m as { id?: string }).id ?? m.t} ref={i === thread.length - 1 ? latest : undefined} className="scroll-mt-20 space-y-2">
            <Question text={m.question} />
            <div className="card max-w-full p-3.5 sm:p-4">
              <p className="mb-2 flex flex-wrap items-center gap-2">
                <Bot aria-hidden className="h-4 w-4 text-accent" />
                {m.type === 'answer' && <Badge tone="neutral">{m.explanation_source === 'ai' ? 'Earlier AI explanation' : 'Computed findings'}</Badge>}
                {m.type === 'answer' && m.provider && m.provider !== 'local' && <Badge tone="neutral">Planned with {providerLabel(m.provider)}</Badge>}
                {m.type === 'clarify' && <Badge tone="accent">Needs clarification</Badge>}
                {m.type === 'decline' && <Badge tone="warn">Not answered</Badge>}
                {m.type === 'error' && <Badge tone="warn">Could not interpret</Badge>}
                {m.type === 'note' && <Badge tone="neutral">Conversation</Badge>}
                {m.type === 'proposal' && <Badge tone="accent">Proposed change</Badge>}
                {m.type === 'proposal' && m.provider && m.provider !== 'local' && <Badge tone="neutral">Planned with {providerLabel(m.provider)}</Badge>}
              </p>
              {m.type === 'proposal' ? (
                <ChatProposal session={session} message={m} id={m.t} onUpdate={onUpdate} />
              ) : m.type === 'answer' ? (
                <>
                  <Outdated session={session} record={m} scope={m.result?.scope} onResultsChange={onResultsChange} />
                  {m.explanation && <Explanation text={m.explanation} />}
                  {m.interpretation && (
                    <div className="mt-3 rounded-xl border border-paper-line bg-paper px-3.5 py-2.5">
                      <p className="mb-1 text-xs font-semibold text-ink-faint">AI interpretation{m.interpreter ? ` · ${m.interpreter.model}` : ''}</p>
                      <Explanation text={m.interpretation} />
                    </div>
                  )}
                  {m.provider_notes?.map((note) => <p key={note} className="mt-2 text-xs text-ink-soft">{note}</p>)}
                  {[m.result, ...(m.more_results ?? [])].map((result, step) => result && (
                    <div className="mt-3" key={step}>
                      {step > 0 && <p className="mb-2 font-semibold text-ink">{result.title}</p>}
                      <ResultView result={result} compact />
                      <Disclosure summary="Computation details" className="mt-2">
                        <pre className="whitespace-pre-wrap break-all font-mono text-xs">{JSON.stringify({
                          operation: result.operation, parameters: result.params, evidence: result.evidence,
                          resolution: result.resolution, schema: m.schema_version, provider: m.provider, model: m.model,
                        }, null, 2)}</pre>
                      </Disclosure>
                    </div>
                  ))}
                </>
              ) : (
                <>
                  <p className="text-ink">{m.message}</p>
                  {m.options && m.options.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-2">
                      {/* Prepared choices run directly; choices suggested by the AI are sent back as a typed answer. */}
                      {m.options.map((o, index) => <button key={o} type="button" className="btn-secondary py-1.5 text-left"
                        disabled={busy}
                        onClick={() => (m.clarification_id ? ask(m.question, { clarificationId: m.clarification_id, choice: index }) : ask(o))}>{o}</button>)}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        ))}
        {busy && <div ref={waiting} className="scroll-mb-40 space-y-1">
          <Question text={asked} />
          <Spinner label="Analysing…" />
        </div>}
      </div>

      {/* The composer follows the reader down a long conversation and stops with it, above the page footer. */}
      <div className="sticky bottom-0 z-20 -mx-2 space-y-2 border-t border-paper-line bg-paper/95 px-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] pt-2 backdrop-blur">
        {failure && <ErrorNote>
          {failure.message}
          {failure.fromProvider && <span className="mt-1.5 flex flex-wrap gap-3">
            {assistance.allowed && <button type="button" className="link" onClick={() => { assistance.localOnly(); setFailure(null); }}>Use local chat only</button>}
            <button type="button" className="link" onClick={() => setSettings(true)}>Open chat settings</button>
          </span>}
        </ErrorNote>}
        {started && more && <div className="flex max-h-32 flex-wrap gap-2 overflow-y-auto">{suggestions.map(chip)}</div>}
        <form onSubmit={submit} className="flex items-center gap-2">
          <label htmlFor="chat-q" className="sr-only">Question about your dataset</label>
          {/* 16px text on phones stops the browser zooming in on focus. Read-only, not disabled, while busy: focus stays. */}
          <input id="chat-q" className="input min-w-0 flex-1 border-ink/40 py-2.5 text-base sm:text-sm" maxLength={1000} placeholder="Ask about this dataset"
            value={q} onChange={(e) => setQ(e.target.value)} readOnly={busy} />
          {busy
            ? <button type="button" className="btn-secondary px-4" onClick={() => chatRequest.current?.abort()}>Cancel</button>
            : <button type="submit" className="btn-primary px-4" disabled={!q.trim()}><Send aria-hidden className="h-4 w-4" /> Ask</button>}
          <button ref={settingsButton} type="button" className="btn-secondary px-2.5 py-2.5" aria-label="Chat settings" title="Chat settings"
            aria-haspopup="dialog" onClick={() => setSettings(true)}><Settings2 aria-hidden className="h-4 w-4" /></button>
        </form>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs text-ink-soft">
          <p className="flex flex-wrap items-center gap-x-2">
            <span aria-hidden className={`h-2 w-2 rounded-full ${DOT[status.tone]}`} />
            <span role="status">{status.text}</span>
            {assistance.ready && !assistance.allowed && !assistance.asking &&
              <button type="button" className="link" onClick={() => setSettings(true)}>Allow {assistance.label} assistance</button>}
          </p>
          <p className="flex flex-wrap gap-x-4">
            {started && suggestions.length > 0 && <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)}>Suggestions</button>}
            {thread.length > 0 && <button type="button" className="link disabled:cursor-default disabled:no-underline disabled:opacity-75" disabled={busy || reset}
              title="Stops assuming names, filters and charts from earlier questions. Saved results stay."
              onClick={() => { setReset(true); setQ(''); setTransient([]); }}>{reset ? 'Next question starts a new analysis' : 'Start a new analysis'}</button>}
          </p>
        </div>
      </div>

      <AssistanceSettings a={assistance} sid={sid} open={settings} busy={busy}
        onClose={() => { setSettings(false); settingsButton.current?.focus(); }} />
    </div>
  );
}

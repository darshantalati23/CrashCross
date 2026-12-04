import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Send, KeyRound, Bot } from 'lucide-react';
import { api, ApiError, ChatRecord, Health, ModelCheck, ProviderStatus, ResultsChange, SessionPayload } from './api';
import { Outdated, ResultView } from './ResultView';
import { sessionRef, useSessionState } from './sessionState';
import { Badge, Callout, Disclosure, ErrorNote } from '../components/ui';

// Text models with a published free tier; project access and quotas still apply.
// Checked 2026-11-20: https://ai.google.dev/gemini-api/docs/pricing
const GEMINI_PRESETS = [
  { id: 'gemini-3.1-flash-lite', label: 'Gemini 3.1 Flash Lite (default)' },
  { id: 'gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash Lite' },
  { id: 'gemini-3-flash-preview', label: 'Gemini 3 Flash (preview)' },
];
const defaultModel = (provider: string) => (provider === 'gemini' ? GEMINI_PRESETS[0].id : 'auto');
const FREE_TIER = ['groq', 'gemini'];

// What the server last observed for its own key. "Configured" means present but not yet proven to work.
const STATUS: Record<ProviderStatus, [string, 'ok' | 'neutral' | 'warn']> = {
  working: ['Verified working', 'ok'], configured: ['Key configured, not yet verified', 'neutral'],
  not_configured: ['No server key', 'neutral'], rate_limited: ['Rate limit reached', 'warn'],
  invalid_model: ['Model not available', 'warn'], auth_failed: ['Key rejected', 'warn'],
  timeout: ['Timed out', 'warn'], unavailable: ['Provider unavailable', 'warn'],
};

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

export function Chat({ session, health, onResultsChange }: {
  session: SessionPayload; health: Health; onResultsChange: ResultsChange;
}) {
  const saved = session.results.filter((r) => r.kind === 'chat') as (ChatRecord & { id: string; created: string })[];
  // The conversation and its settings stay with the session while other tabs are open.
  const sid = session.session_id;
  const [transient, setTransient] = useSessionState<ChatRecord[]>(sid, 'chat.unsaved', []);
  const [q, setQ] = useSessionState(sid, 'chat.draft', '');
  const [busy, setBusy] = useSessionState(sid, 'chat.busy', false);
  const [error, setError] = useSessionState<string | null>(sid, 'chat.error', null);
  const [byok, setByok] = useSessionState(sid, 'chat.key', ''); // page memory only; never written to storage
  const [allowAi, setAllowAi] = useSessionState(sid, 'chat.allowAi', false);
  const [interpret, setInterpret] = useSessionState(sid, 'chat.interpret', false); // separate consent: summary statistics leave the server
  const [reset, setReset] = useSessionState(sid, 'chat.reset', false);
  const [ai, setAi] = useState(health.ai); // refreshed after a provider failure so its status stays current
  const providers = ai.providers;
  const usable = providers.filter((p) => p.server_configured || ai.byok_allowed);
  // The server's default (Groq) comes first, then another free-tier provider it holds a key for.
  // A paid provider is only used once the visitor selects it.
  const preferred = usable.find((p) => p.id === ai.default_provider);
  const free = usable.find((p) => p.server_configured && FREE_TIER.includes(p.id));
  const [provider, setProvider] = useSessionState(sid, 'chat.provider',
    (preferred?.server_configured ? preferred : free ?? preferred)?.id ?? 'groq');
  const [model, setModel] = useSessionState(sid, 'chat.model', defaultModel(provider));
  const [discovered, setDiscovered] = useSessionState<string[]>(sid, 'chat.models', []);
  const [check, setCheck] = useSessionState<ModelCheck | null>(sid, 'chat.check', null); // last successful discovery/validation
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useSessionState<string | null>(sid, 'chat.checkError', null);
  const endRef = useRef<HTMLDivElement>(null);
  const checkRequest = useRef<AbortController | null>(null);
  const chatRequest = sessionRef<AbortController>(sid, 'chat.request'); // a question keeps running across tabs
  useEffect(() => () => checkRequest.current?.abort(), []);
  const cancelCheck = () => {
    checkRequest.current?.abort();
    checkRequest.current = null;
    setChecking(false);
  };
  const cur = providers.find((p) => p.id === provider);
  // A key is only sent for the provider the user selected; a server-managed key needs none.
  const useKey = health.ai.byok_allowed && byok.trim().length > 0;
  const aiOn = allowAi && !!cur && (useKey || cur.server_configured) && !checking;
  const llm = () => ({ provider, key: useKey ? byok.trim() : undefined, model: check && check.provider === provider ? check.model : model });

  const verify = async (m: string) => {
    cancelCheck();
    const controller = new AbortController();
    checkRequest.current = controller;
    setChecking(true);
    setCheckError(null);
    setCheck(null);
    try {
      const c = await api.models({ provider, key: useKey ? byok.trim() : undefined, model: m }, controller.signal);
      if (checkRequest.current !== controller) return;
      setDiscovered((previous) => c.auto ? c.models : [...new Set([...previous, ...c.models])]);
      setCheck(c);
    } catch (e) {
      if (checkRequest.current === controller) setCheckError((e as ApiError).message);
    } finally {
      if (checkRequest.current === controller) { checkRequest.current = null; setChecking(false); }
    }
  };
  // Changing provider or key invalidates the earlier check and the model choice.
  const resetCheck = (nextProvider = provider) => {
    cancelCheck(); setCheck(null); setCheckError(null); setDiscovered([]); setModel(defaultModel(nextProvider));
  };
  const presets = provider === 'gemini' ? GEMINI_PRESETS : [];


  const thread = useMemo(() => {
    const all = [...saved.map((r) => ({ ...r, t: r.created })), ...transient.map((r, i) => ({ ...r, t: (r as { _t?: string })._t ?? String(i) }))];
    return all.sort((a, b) => String(a.t).localeCompare(String(b.t)));
  }, [saved, transient]);

  const ask = async (question: string, options?: { local?: boolean; clarificationId?: string; choice?: number }) => {
    if (!question.trim() || chatRequest.current) return;
    const controller = new AbortController();
    chatRequest.current = controller;
    setQ(question);
    setBusy(true);
    setError(null);
    try {
      const sendAi = aiOn && !options?.local && !options?.clarificationId;
      const res = await api.chat(session.session_id, question.trim(), sendAi ? llm() : undefined, {
        signal: controller.signal, allowAi: sendAi, interpret: sendAi && interpret, clarificationId: options?.clarificationId,
        choice: options?.choice, reset: !options?.clarificationId && reset,
      });
      if (res.type === 'answer' && res.id) {
        onResultsChange((current) => {
          const retained = new Set(res.retained_result_ids ?? current.map((r) => r.id));
          return [...current.filter((r) => retained.has(r.id) && r.id !== res.id), res as ChatRecord & { id: string; created: string }];
        });
      }
      else setTransient((t) => [...t, { ...res, _t: new Date().toISOString() } as ChatRecord]);
      if (res.type === 'answer' || res.type === 'clarify' || res.type === 'note') setQ('');
      setReset(false);
      setTimeout(() => endRef.current?.scrollIntoView({ block: 'end' }), 50);
    } catch (e) {
      const err = e as ApiError;
      setError(err.code === 'ai_auth' && useKey ? 'The API key you entered was rejected by the provider.' : err.message);
      if (err.code?.startsWith('ai_')) api.health().then((h) => setAi(h.ai)).catch(() => { /* keep the last status */ });
    } finally {
      chatRequest.current = null;
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    ask(q);
  };

  return (
    <div className="space-y-5">
      <Callout kind="note" title="How chat answers are produced">
        <p>
          Suggested analyses run on <strong>your uploaded dataset</strong> using the EDAgent server. The server computes and explains each
          result. Optional AI planning helps interpret questions the server cannot route locally.
        </p>
      </Callout>

      {usable.length > 0 && <Disclosure summary={checkError ? 'Provider settings · check failed' : 'Provider settings'} className="plate p-5">
      <div className="space-y-4">
        <label className="flex items-start gap-2 text-sm text-ink">
          <input type="checkbox" className="mt-1" checked={allowAi} onChange={(e) => setAllowAi(e.target.checked)} />
          <span>Allow AI planning. Questions that need AI, your column names and their roles are shared with the selected provider.
            Names from your file, identifiers, email addresses and long numbers that are recognised in a question are replaced by
            placeholders first. Anything else you type is sent as written, so leave other private details out.</span>
        </label>
        <label className="flex items-start gap-2 text-sm text-ink">
          <input type="checkbox" className="mt-1" checked={interpret} disabled={!allowAi} onChange={(e) => setInterpret(e.target.checked)} />
          <span>Also ask for an AI interpretation. This shares computed figures (never row listings), including those of a record you
            ask to compare, and category labels; record names and other private labels are replaced. It is withheld when a figure or comparison in it does not match the computed results; that check cannot catch every mistake.</span>
        </label>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="llm-provider" className="block text-sm font-semibold text-ink">Provider</label>
            <select id="llm-provider" className="input mt-1" value={provider} disabled={busy} onChange={(e) => { setProvider(e.target.value); setByok(''); resetCheck(e.target.value); }}>
              {!cur || !usable.includes(cur) ? <option value={provider}>Choose a provider…</option> : null}
              {usable.map((p) => <option key={p.id} value={p.id}>{p.label}{p.server_configured ? ' (server key)' : ''}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="llm-model" className="block text-sm font-semibold text-ink">Model</label>
            <select id="llm-model" className="input mt-1" value={model} disabled={busy}
              onChange={(e) => { cancelCheck(); setModel(e.target.value); setCheck(null); setCheckError(null); }}>
              {presets.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              <option value="auto">Auto</option>
              {discovered.filter((m) => !presets.some((p) => p.id === m)).map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
          <button type="button" className="btn-secondary" disabled={busy || checking || !cur || !(useKey || cur.server_configured)} onClick={() => verify(model)}>
            {checking ? 'Checking…' : 'Check key & model'}
          </button>
          {checking && <button type="button" className="btn-secondary" onClick={cancelCheck}>Cancel check</button>}
        </div>
        {cur?.server_configured && !useKey && cur.status && (
          <p className="text-xs text-ink-soft" role="status">
            <Badge tone={STATUS[cur.status][1]}>{STATUS[cur.status][0]}</Badge>{' '}
            {cur.detail}{cur.retry_after_seconds ? ` Retry in about ${cur.retry_after_seconds} seconds.` : ''}
          </p>
        )}
        {provider === 'gemini' && <p className="text-xs text-ink-soft">Presets have a published free tier; project quotas and billing settings apply. You can chat without checking first. Checks stop within 25 seconds.</p>}
        {provider === 'groq' && <p className="text-xs text-ink-soft">Auto uses {ai.default_models?.groq ?? 'the server’s Groq model'} and moves to another Groq model only if that one is rate limited or withdrawn.</p>}
        {health.ai.byok_allowed && (
          <div className="border-t border-paper-line pt-3">
            <label htmlFor="byok" className="flex items-center gap-2 text-sm font-semibold text-ink"><KeyRound aria-hidden className="h-4 w-4 text-accent" /> API key{cur?.server_configured ? ' (optional — this server has one)' : ''}</label>
            <input id="byok" type="password" autoComplete="off" spellCheck={false} className="input mt-1 w-full max-w-md" placeholder={cur?.key_hint}
              value={byok} onChange={(e) => { setByok(e.target.value); resetCheck(); }} />
            <p className="mt-1 text-xs text-ink-soft">
              Kept in this tab’s memory only, sent over HTTPS to this server with each request and forwarded only to the provider selected above
              (never guessed from the key). Never saved or logged. Usage is billed to your account.
            </p>
          </div>
        )}
        {check && (
          <p className="text-sm" role="status">
            <Badge tone="ok">Ready</Badge> {check.model}{check.auto ? ' (chosen by Auto)' : ''} — model check passed.
            {check.failures.length > 0 && <span className="text-ink-soft"> Skipped: {check.failures.map((f) => `${f.model} (${f.reason})`).join('; ')}</span>}
          </p>
        )}
        {checkError && <ErrorNote>{checkError}</ErrorNote>}
      </div></Disclosure>}

      <div className="space-y-4" aria-live="polite">
        {thread.length === 0 && (
          <div className="card p-5 text-sm text-ink-soft">
            Ask a question about <strong className="text-ink">{session.filename}</strong>. Try one of the suggestions below.
          </div>
        )}
        {thread.map((m, i) => (
          <div key={(m as { id?: string }).id ?? i} className="space-y-2.5">
            <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-obsidian px-4 py-2.5 text-sm font-medium text-white shadow-card">{m.question}</p>
            <div className="plate max-w-full p-5">
              <p className="mb-2.5 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-ink-faint">
                <Bot aria-hidden className="h-4 w-4 text-accent" />
                {m.type === 'answer' && <Badge tone="neutral">{m.explanation_source === 'ai' ? 'Earlier AI explanation' : 'Computed findings'}</Badge>}
                {m.type === 'clarify' && <Badge tone="accent">Needs clarification</Badge>}
                {m.type === 'decline' && <Badge tone="warn">Not answered</Badge>}
                {m.type === 'error' && <Badge tone="warn">Could not interpret</Badge>}
                {m.type === 'note' && <Badge tone="neutral">Conversation</Badge>}
              </p>
              {m.type === 'answer' ? (
                <>
                  <Outdated session={session} record={m} scope={m.result?.scope} onResultsChange={onResultsChange} />
                  {m.explanation && <Explanation text={m.explanation} />}
                  {m.interpretation && (
                    <div className="mt-3 rounded-xl border border-paper-line bg-paper px-4 py-3">
                      <p className="mb-1 text-xs font-semibold text-ink-faint">AI interpretation{m.interpreter ? ` · ${m.interpreter.model}` : ''}</p>
                      <Explanation text={m.interpretation} />
                    </div>
                  )}
                  {m.provider_notes?.map((note) => <p key={note} className="mt-2 text-xs text-ink-soft">{note}</p>)}
                  {[m.result, ...(m.more_results ?? [])].map((result, step) => result && (
                    <div className="mt-3.5" key={step}>
                      {step > 0 && <p className="mb-2 font-semibold text-ink">{result.title}</p>}
                      <ResultView result={result} compact />
                      <Disclosure summary="Computation details" className="mt-2.5">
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
                    <div className="mt-3 flex flex-wrap gap-2">
                      {/* Prepared choices run directly; choices suggested by the AI are sent back as a typed answer. */}
                      {m.options.map((o, index) => <button key={o} type="button" className="btn-secondary"
                        disabled={busy}
                        onClick={() => (m.clarification_id ? ask(m.question, { clarificationId: m.clarification_id, choice: index }) : ask(o))}>{o}</button>)}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        ))}
        <div ref={endRef} />
      </div>

      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex flex-wrap gap-2">
        {(session.suggestions ?? []).map((s) => <button key={s} type="button" className="btn-secondary text-xs" disabled={busy} onClick={() => ask(s, { local: true })}>{s}</button>)}
        {saved.length > 0 && <button type="button" className="btn-secondary text-xs" disabled={busy || reset}
          onClick={() => { setReset(true); setQ(''); setTransient([]); }}>{reset ? 'Next question starts a new analysis' : 'Start a new analysis'}</button>}
      </div>
      <form onSubmit={submit} className="plate flex flex-wrap gap-2.5 p-3.5">
        <label htmlFor="chat-q" className="sr-only">Question about your dataset</label>
        <input id="chat-q" className="input min-w-0 flex-1 basis-48" maxLength={1000} placeholder="Ask about this dataset"
          value={q} onChange={(e) => setQ(e.target.value)} readOnly={busy} />{/* read-only, not disabled: keyboard focus stays */}
        <button type="submit" className="btn-primary" disabled={busy || !q.trim()}>
          <Send aria-hidden className="h-4 w-4" /> {busy ? 'Analysing…' : 'Ask'}
        </button>
        {busy && <button type="button" className="btn-secondary" onClick={() => chatRequest.current?.abort()}>Cancel</button>}
      </form>
    </div>
  );
}

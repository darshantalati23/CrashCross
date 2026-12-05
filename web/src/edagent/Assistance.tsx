/**
 * AI assistance for chat: consent, the provider and model, and the settings panel that holds them.
 *
 * Consent is given per provider and lives with the analysis session in page memory. Nothing is sent
 * to a provider until it is given, switching providers withdraws it, and AI interpretation (which
 * sends computed figures) stays a separate choice that is never switched on with it.
 */
import { useEffect, useRef, useState } from 'react';
import { KeyRound, X } from 'lucide-react';
import { api, ApiError, Health, ModelCheck, ProviderStatus } from './api';
import { useSessionState } from './sessionState';
import { Badge, ErrorNote } from '../components/ui';

// Text models with a published free tier; project access and quotas still apply.
// Checked 2026-11-20: https://ai.google.dev/gemini-api/docs/pricing
const GEMINI_PRESETS = [
  { id: 'gemini-3.1-flash-lite', label: 'Gemini 3.1 Flash Lite (default)' },
  { id: 'gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash Lite' },
  { id: 'gemini-3-flash-preview', label: 'Gemini 3 Flash (preview)' },
];
const defaultModel = (provider: string) => (provider === 'gemini' ? GEMINI_PRESETS[0].id : 'auto');

// What the server last observed for its own key. "Configured" means present but not yet proven to work.
const STATUS: Record<ProviderStatus, [string, 'ok' | 'neutral' | 'warn']> = {
  working: ['Verified working', 'ok'], configured: ['Key configured, not yet verified', 'neutral'],
  not_configured: ['No server key', 'neutral'], rate_limited: ['Rate limit reached', 'warn'],
  invalid_model: ['Model not available', 'warn'], auth_failed: ['Key rejected', 'warn'],
  timeout: ['Timed out', 'warn'], unavailable: ['Provider unavailable', 'warn'],
};

export function useAssistance(sid: string, health: Health) {
  const [ai, setAi] = useState(health.ai); // refreshed after a provider failure so its status stays current
  const [key, setKey] = useSessionState(sid, 'chat.key', ''); // page memory only; never written to storage
  const [consented, setConsented] = useSessionState<string | null>(sid, 'chat.planningConsent', null);
  const [declined, setDeclined] = useSessionState<string | null>(sid, 'chat.consentDeclined', null);
  const [interpret, setInterpret] = useSessionState(sid, 'chat.interpret', false);
  const [provider, setProviderName] = useSessionState(sid, 'chat.provider', 'groq');
  const [model, setModel] = useSessionState(sid, 'chat.model', defaultModel(provider));
  const current = ai.providers.find((p) => p.id === provider);
  // A key is only sent for the provider the user selected; a server-managed key needs none.
  const ownKey = health.ai.byok_allowed && key.trim() ? key.trim() : undefined;
  const ready = Boolean(current?.server_configured || ownKey);
  const allowed = consented === provider;
  const label = current?.label ?? provider;

  return {
    ai, provider, label, current, model, setModel, key, setKey, ownKey, ready, allowed, interpret, setInterpret,
    /** The notice is shown until this provider has been allowed or turned down. */
    asking: ready && !allowed && declined !== provider,
    llm: { provider, key: ownKey, model },
    allow: () => setConsented(provider),
    localOnly: () => { setConsented(null); setInterpret(false); setDeclined(provider); },
    // Consent belongs to one provider, so choosing another withdraws it and never falls over by itself.
    setProvider: (next: string) => { setProviderName(next); setKey(''); setConsented(null); setInterpret(false); setModel(defaultModel(next)); },
    refresh: () => { api.health().then((h) => setAi(h.ai)).catch(() => { /* keep the last status */ }); },
  };
}

export type Assistance = ReturnType<typeof useAssistance>;

/** The chat mode in a few words. */
export function assistanceStatus(a: Assistance): { text: string; tone: 'ok' | 'neutral' | 'warn' } {
  if (!a.ready) return { text: `Local only · ${a.label} unavailable (no key)`, tone: 'neutral' };
  if (!a.allowed) return { text: 'Local only', tone: 'neutral' };
  const seen = a.ownKey ? undefined : a.current?.status;
  if (seen && STATUS[seen][1] === 'warn') return { text: `${a.label} assistance on · ${STATUS[seen][0].toLowerCase()}`, tone: 'warn' };
  return { text: `${a.label} assistance on${a.interpret ? ' · with interpretation' : ''}`, tone: 'ok' };
}

/** The full account of what planning sends, folded away until wanted. */
function WhatIsShared({ label }: { label: string }) {
  return (
    <details className="text-xs leading-relaxed text-ink-soft">
      <summary className="cursor-pointer font-semibold text-accent-dark">What is shared</summary>
      <p className="mt-1">Allowing it sends {label} your question (with recognised names, identifiers, e-mail addresses and long numbers
        masked), the column names and roles, the row count, and the operation and columns of the previous step.</p>
      <p className="mt-1">The file name, uploaded rows, cell values, earlier questions and results are not sent for planning. Names or
        other text you type that EDAgent does not recognise can still reach {label}, and column names can be revealing on their own. You
        can return to local chat at any time.</p>
    </details>
  );
}

export function ConsentNotice({ a }: { a: Assistance }) {
  return (
    <section aria-label="AI assistance" className="rounded-xl border border-accent/40 bg-accent-soft/60 px-3.5 py-3 text-sm text-ink-soft">
      <p><strong className="text-ink">Let {a.label} help with questions local chat can’t read?</strong>{' '}
        Your question and column names are shared; uploaded rows stay on the EDAgent server.</p>
      <div className="my-2 flex flex-wrap items-center gap-2">
        <button type="button" className="btn-primary px-4 py-1.5" onClick={a.allow}>Allow {a.label} assistance</button>
        <button type="button" className="btn-secondary px-4 py-1.5" onClick={a.localOnly}>Keep local only</button>
      </div>
      <WhatIsShared label={a.label} />
    </section>
  );
}

/** A side panel on wide screens and a bottom sheet on phones; the browser traps and restores focus. */
export function AssistanceSettings({ a, sid, open, busy, onClose }: {
  a: Assistance; sid: string; open: boolean; busy: boolean; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [discovered, setDiscovered] = useSessionState<string[]>(sid, 'chat.models', []);
  const [check, setCheck] = useSessionState<ModelCheck | null>(sid, 'chat.check', null); // last successful discovery/validation
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useSessionState<string | null>(sid, 'chat.checkError', null);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    const panel = dialog.current;
    if (open && panel && !panel.open) panel.showModal();
    else if (!open && panel?.open) panel.close();
  }, [open]);

  const cancel = () => { request.current?.abort(); request.current = null; setChecking(false); };
  // Changing provider or key invalidates the earlier check and the discovered models.
  const forget = () => { cancel(); setCheck(null); setCheckError(null); setDiscovered([]); };
  const verify = async () => {
    cancel();
    const controller = new AbortController();
    request.current = controller;
    setChecking(true);
    setCheckError(null);
    setCheck(null);
    try {
      const found = await api.models(a.llm, controller.signal);
      if (request.current !== controller) return;
      setDiscovered(found.auto ? found.models : [...new Set([...discovered, ...found.models])]);
      setCheck(found);
    } catch (e) {
      if (request.current === controller) setCheckError((e as ApiError).message);
    } finally {
      if (request.current === controller) { request.current = null; setChecking(false); }
    }
  };

  const presets = a.provider === 'gemini' ? GEMINI_PRESETS : [];
  const usable = a.ai.providers.filter((p) => p.id === 'groq' || p.server_configured || a.ai.byok_allowed);
  const current = a.current;

  return (
    <dialog ref={dialog} aria-labelledby="chat-settings-title" onClose={onClose}
      onClick={(e) => { if (e.target === dialog.current) onClose(); }}
      className="fixed inset-x-0 bottom-0 top-auto m-0 max-h-[85dvh] w-full max-w-full overflow-y-auto rounded-t-2xl border-2 border-ink bg-white p-0 text-ink shadow-elevated backdrop:bg-obsidian/45 sm:bottom-4 sm:left-auto sm:right-4 sm:max-w-md sm:rounded-2xl">
      <div className="space-y-4 p-4 sm:p-5">
        <div className="flex items-center justify-between gap-3">
          <h3 id="chat-settings-title" className="font-serif text-lg font-semibold">Chat settings</h3>
          <button type="button" className="btn-secondary px-2 py-2" aria-label="Close chat settings" onClick={onClose}><X aria-hidden className="h-4 w-4" /></button>
        </div>

        <section className="space-y-2 rounded-xl border border-paper-line bg-paper px-3.5 py-3 text-sm">
          <p role="status"><Badge tone={assistanceStatus(a).tone}>{assistanceStatus(a).text}</Badge></p>
          {a.ready
            ? <>
                <button type="button" className={a.allowed ? 'btn-secondary py-1.5' : 'btn-primary py-1.5'} disabled={busy}
                  onClick={a.allowed ? a.localOnly : a.allow}>{a.allowed ? 'Use local chat only' : `Allow ${a.label} assistance`}</button>
                <WhatIsShared label={a.label} />
              </>
            : <p className="text-ink-soft">{a.label} has no configured key, so questions are answered locally. Charts, searches and reports work as usual.</p>}
          <label className="flex items-start gap-2 border-t border-paper-line pt-2 text-ink">
            <input type="checkbox" className="mt-1" checked={a.interpret} disabled={!a.allowed} onChange={(e) => a.setInterpret(e.target.checked)} />
            <span>Also ask for an AI interpretation. <span className="text-ink-soft">This separately shares computed figures (never row
              listings), including those of a record you ask to compare, and category labels; record names and other private labels are
              replaced. A reading that does not match the figures is withheld; that check cannot catch every mistake.</span></span>
          </label>
        </section>

        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1">
            <label htmlFor="llm-provider" className="block text-sm font-semibold">Provider</label>
            <select id="llm-provider" className="input mt-1 w-full" value={a.provider} disabled={busy}
              onChange={(e) => { forget(); a.setProvider(e.target.value); }}>
              {!current || !usable.includes(current) ? <option value={a.provider}>Choose a provider…</option> : null}
              {usable.map((p) => <option key={p.id} value={p.id}>{p.label}{p.server_configured ? ' (server key)' : ''}</option>)}
            </select>
          </div>
          <div className="min-w-0 flex-1">
            <label htmlFor="llm-model" className="block text-sm font-semibold">Model</label>
            <select id="llm-model" className="input mt-1 w-full" value={a.model} disabled={busy}
              onChange={(e) => { cancel(); a.setModel(e.target.value); setCheck(null); setCheckError(null); }}>
              {presets.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              <option value="auto">{a.provider === 'groq' ? `Auto · ${a.ai.default_models?.groq ?? 'server default'}` : 'Auto'}</option>
              {discovered.filter((m) => !presets.some((p) => p.id === m)).map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-secondary py-1.5" disabled={!a.allowed || busy || checking || !a.ready} onClick={verify}>
            {checking ? 'Checking…' : 'Check key & model'}
          </button>
          {checking && <button type="button" className="btn-secondary py-1.5" onClick={cancel}>Cancel check</button>}
        </div>
        {current?.server_configured && !a.ownKey && current.status && (
          <p className="text-xs text-ink-soft" role="status">
            <Badge tone={STATUS[current.status][1]}>{STATUS[current.status][0]}</Badge>{' '}
            {current.detail}{current.retry_after_seconds ? ` Retry in about ${current.retry_after_seconds} seconds.` : ''}
          </p>
        )}
        {a.provider === 'gemini' && <p className="text-xs text-ink-soft">Presets have a published free tier; project quotas and billing settings apply. You can chat without checking first. Checks stop within 25 seconds.</p>}
        {a.provider === 'groq' && <p className="text-xs text-ink-soft">Auto uses {a.ai.default_models?.groq ?? 'the server’s Groq model'} and moves to another Groq model only if that one is rate limited or withdrawn.</p>}
        {a.ai.byok_allowed && (
          <div className="border-t border-paper-line pt-3">
            <label htmlFor="byok" className="flex items-center gap-2 text-sm font-semibold"><KeyRound aria-hidden className="h-4 w-4 text-accent" /> API key{current?.server_configured ? ' (optional — this server has one)' : ''}</label>
            <input id="byok" type="password" autoComplete="off" spellCheck={false} className="input mt-1 w-full" placeholder={current?.key_hint}
              value={a.key} onChange={(e) => { forget(); a.setModel(defaultModel(a.provider)); a.setKey(e.target.value); }} />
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
      </div>
    </dialog>
  );
}

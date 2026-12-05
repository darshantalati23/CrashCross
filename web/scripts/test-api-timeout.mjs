import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
import ts from 'typescript';
import { createRequire } from 'node:module';
import { renderToStaticMarkup } from 'react-dom/server';
import React from 'react';

const source = readFileSync(new URL('../src/edagent/api.ts', import.meta.url), 'utf8')
  .replace('import.meta.env.VITE_EDAGENT_API_URL', "'https://test.invalid'");
// A modern target keeps `class ApiError extends Error` working with instanceof, as in the real build.
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText;

function client(fetch) {
  const context = {
    exports: {}, AbortController, URLSearchParams, fetch,
    setTimeout: (fn) => setTimeout(fn, 10), clearTimeout,
  };
  vm.runInNewContext(compiled, context);
  return context.exports;
}

test('deadline covers a stalled response body after headers arrive', async () => {
  const { api } = client(async (_url, { signal }) => ({
    ok: true,
    json: () => new Promise((_resolve, reject) => {
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
    }),
  }));
  await assert.rejects(api.models({ provider: 'gemini', model: 'gemini-3.1-flash-lite' }), { code: 'timeout' });
});

test('a model check can be cancelled before headers arrive', async () => {
  const { api } = client((_url, { signal }) => new Promise((_resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
  }));
  const controller = new AbortController();
  const request = api.models({ provider: 'gemini', model: 'auto' }, controller.signal);
  controller.abort();
  await assert.rejects(request, { code: 'cancelled' });
});

test('row search keeps column/value out of URLs and sends no provider key', async () => {
  const { api } = client(async (url, init) => {
    const parsed = new URL(url);
    assert.equal(parsed.searchParams.has('column'), false);
    assert.equal(parsed.searchParams.has('value'), false);
    assert.equal(parsed.searchParams.get('offset'), '100');
    assert.equal(init.method, 'POST');
    assert.deepEqual(JSON.parse(init.body), { column: 'Name & ID', value: 'A+B #1', match: 'eq' });
    assert.equal(init.headers['X-LLM-Api-Key'], undefined);
    return { ok: true, json: async () => ({ total: 1, rows_searched: 109, rows: [] }) };
  });
  const result = await api.rows('session', 100, 50, { column: 'Name & ID', value: 'A+B #1', match: 'eq' });
  assert.equal(result.rows_searched, 109);
});

test('local chat submits a structured choice without provider credentials', async () => {
  const { api } = client(async (url, init) => {
    assert.equal(new URL(url).pathname, '/api/sessions/token/chat');
    assert.equal(init.headers['X-LLM-Provider'], undefined);
    assert.deepEqual(JSON.parse(init.body), {
      question: 'Compare the selected entity', allow_ai: false, clarification_id: 'pending', choice: 1,
    });
    return { ok: true, json: async () => ({ type: 'answer' }) };
  });
  assert.equal((await api.chat('token', 'Compare the selected entity', undefined, {
    allowAi: false, clarificationId: 'pending', choice: 1,
  })).type, 'answer');
});

/** Compile one EDAgent module. `stubs` stands in for the imports a test does not exercise. */
function loadModule(file, stubs = {}) {
  const require = createRequire(import.meta.url);
  const source = readFileSync(new URL(`../src/edagent/${file}`, import.meta.url), 'utf8');
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
  } }).outputText;
  const context = { exports: {}, require: (name) => (name in stubs ? stubs[name] : require(name)) };
  vm.runInNewContext(code, context);
  return context.exports;
}

function renderChat(health, session = { results: [], overview: { kinds: {}, column_info: [] } }, remembered = {}) {
  const ui = Object.fromEntries(
    ['Badge', 'Callout', 'Disclosure', 'ErrorNote', 'Spinner'].map((name) => [name, ({ children }) => React.createElement('div', null, children)]),
  );
  const state = loadModule('sessionState.ts', { './api': {} });
  for (const [name, value] of Object.entries(remembered)) state.remember(session.session_id, name, value);
  const shared = { './api': {}, './sessionState': state, '../components/ui': ui };
  const { Chat } = loadModule('Chat.tsx', { ...shared, './Assistance': loadModule('Assistance.tsx', shared), './ResultView': {}, './ChatProposal': {} });
  return renderToStaticMarkup(React.createElement(Chat, { session, health, onResultsChange() {} }));
}

test('Gemini presets render without discovery after choosing Gemini', () => {
  const html = renderChat({ ai: { server_configured: true, byok_allowed: false,
      providers: [{ id: 'gemini', label: 'Google Gemini', server_configured: true }] } },
  undefined, { 'chat.provider': 'gemini' });
  assert.match(html, /value="gemini-3.1-flash-lite" selected=""/);
  assert.match(html, /value="gemini-3.5-flash-lite"/);
  assert.match(html, /value="gemini-3-flash-preview"/);
});

test('a fresh chat offers Groq with the server model and waits for planning consent', () => {
  const html = renderChat({ ai: { byok_allowed: false, default_models: { groq: 'openai/gpt-oss-120b' },
    providers: [{ id: 'groq', label: 'GroqCloud', server_configured: true }] } });
  assert.match(html, /value="groq" selected=""/);
  assert.match(html, /openai\/gpt-oss-120b/);
  assert.match(html, /Allow GroqCloud assistance/);
  assert.doesNotMatch(html, /checked=""/);
});

// The server writes the suggestions from the column roles (see api/tests/test_profiling_eda.py).
test('suggested questions can be asked without a provider', () => {
  const html = renderChat({ ai: { providers: [], server_configured: false, byok_allowed: false } }, {
    filename: 'sales.csv', results: [], suggestions: ['Show a histogram of Revenue'], overview: { rows: 3, kinds: {}, column_info: [] },
  });
  assert.match(html, /<button[^>]*>Show a histogram of Revenue<\/button>/);
  assert.match(html, /id="chat-q"[^>]*placeholder="Ask about this dataset"/);
  assert.doesNotMatch(html, /disabled=""[^>]*>Show a histogram|Provider settings/);
});

const GROQ = { ai: { byok_allowed: false, providers: [{ id: 'groq', label: 'Groq', server_configured: true }] } };
const EMPTY = { results: [], overview: { kinds: {}, column_info: [] } };

test('the consent notice gives way to a one-line status once decided', () => {
  const notice = /Let Groq help with questions/;
  assert.match(renderChat(GROQ), notice);
  const allowed = renderChat(GROQ, EMPTY, { 'chat.planningConsent': 'groq' });
  assert.doesNotMatch(allowed, notice);
  assert.match(allowed, /role="status">Groq assistance on</);
  assert.doesNotMatch(allowed, /checked=""/); // interpretation stays a separate choice
  const declined = renderChat(GROQ, EMPTY, { 'chat.consentDeclined': 'groq' });
  assert.doesNotMatch(declined, notice);
  assert.match(declined, /role="status">Local only<[\s\S]*Allow Groq assistance/);
  const unavailable = renderChat({ ai: { byok_allowed: false, providers: [{ id: 'groq', label: 'Groq', server_configured: false }] } });
  assert.doesNotMatch(unavailable, notice);
  assert.match(unavailable, /Local only · Groq unavailable \(no key\)/);
});

test('consent given to one provider does not carry to another', () => {
  const html = renderChat({ ai: { byok_allowed: false, providers: [{ id: 'gemini', label: 'Google Gemini', server_configured: true }] } },
    EMPTY, { 'chat.planningConsent': 'groq', 'chat.provider': 'gemini' });
  assert.match(html, /Let Google Gemini help/);
});

test('filters keep a settled label exact until the condition is edited', () => {
  const { fromFilters, toFilters } = loadModule('Filters.tsx', { './api': {}, '../components/ui': {} });
  const columns = [{ name: 'Name', kind: 'categorical' }, { name: 'Score', kind: 'numeric' }];
  const settled = [{ column: 'Name', op: 'eq', value: 'Vishesh Kumar Shah', exact: true }, { column: 'Score', op: 'gt', value: 3 }];
  assert.deepEqual(JSON.parse(JSON.stringify(toFilters(fromFilters(settled), columns))), settled);
  const typed = [{ column: 'Name', op: 'contains', text: 'Shah' }];
  assert.equal(toFilters(typed, columns)[0].exact, undefined);
  assert.equal(toFilters(typed, columns, true)[0].exact, true);
});

test('a row search explains what it did with the typed value', () => {
  const { explain } = loadModule('Rows.tsx', { './api': {}, './ResultView': {}, '../components/ui': {} });
  const column = { name: 'Name', role: 'entity' };
  const matched = { status: 'matched', method: 'fuzzy_corrected', value: 'Vishesh Kumar Shah', matched_rows: 1, candidates: ['Vishesh Kumar Shah'] };
  assert.equal(explain({ column: 'Name', value: 'Vishsh Shah', match: 'smart' }, matched, column).text, 'Matched “Vishsh Shah” to “Vishesh Kumar Shah”.');
  const shared = explain({ column: 'Name', value: 'Maya Rao', match: 'smart' }, { ...matched, method: 'ordered_tokens', matched_rows: 2, value: 'Maya Avani Rao' }, column);
  assert.match(shared.text, /2 rows carry that label; they may be different records/);
  const offered = { status: 'suggestions', method: 'contains', matched_rows: 0, candidates: ['Vishesh Kumar Shah'] };
  assert.deepEqual(JSON.parse(JSON.stringify(explain({ column: 'Name', value: 'Vishsh', match: 'contains' }, offered, column))),
    { text: 'No Name contains “Vishsh”. Did you mean:', offer: true });
  assert.equal(explain({ column: 'Name', value: 'Vishsh', match: 'contains', strict: true }, offered, column).offer, undefined);
  // Many labels contain "a": nothing is said about one label.
  assert.equal(explain({ column: 'Name', value: 'a', match: 'contains' }, { status: 'matched', method: 'contains', matched_rows: 5, candidates: [] }, column), null);
  assert.match(explain({ column: 'Name', value: 'Maya Rao', match: 'smart' }, { status: 'unmatched', method: 'filtered_out', matched_rows: 0, candidates: [] }, column).text,
    /not among the rows the global filters leave/);
});

test('a load that finishes after its panel is gone is discarded', () => {
  const removed = [];
  let cleanup;
  const react = { useRef: (v) => ({ current: v }), useCallback: (f) => f, useEffect: (f) => { cleanup = f(); },
    useState: () => [], useSyncExternalStore: () => undefined };
  const { useStillWanted } = loadModule('sessionState.ts', { react, './api': { api: { remove: (sid) => { removed.push(sid); return Promise.resolve(); } } } });
  const wanted = useStillWanted();
  assert.equal(wanted({ session_id: 'kept' }), true);
  cleanup();
  assert.equal(wanted({ session_id: 'late' }), false);
  assert.deepEqual(removed, ['late']);
});

test('a catalogue dataset is opened by id, with no address from the browser', async () => {
  const { api } = client(async (url, init) => {
    assert.equal(new URL(url).pathname, '/api/library/bike-daily/sessions');
    assert.deepEqual(JSON.parse(init.body), { version: 'a6bcf826782d' });
    return { ok: true, json: async () => ({ session_id: 's' }) };
  });
  assert.equal((await api.openDataset('bike-daily', 'a6bcf826782d')).session_id, 's');
});

test('a refused filter carries the choices offered by the server', async () => {
  const choices = [{ label: 'North', filters: [{ column: 'Section', op: 'ne', value: 'North', exact: true }] }];
  const { api } = client(async () => ({ ok: false, status: 422, json: async () => ({ error: { code: 'needs_choice', message: 'Which?', choices } }) }));
  await assert.rejects(api.filters('s', [], 'all'), (error) => error.code === 'needs_choice' && error.choices[0].label === 'North');
});

test('a lookup renders identifier digits verbatim and groups measurement digits', () => {
  const DataTable = ({ rows, columns }) => React.createElement('div', null, columns.map((c) =>
    React.createElement('span', { key: c.key }, c.format(rows[0][c.key]))));
  const { ResultView, formatBytes } = loadModule('ResultView.tsx', { './api': {}, '../components/Plot': {}, '../components/ui': { DataTable } });
  assert.deepEqual([512, 4300, 2500000].map(formatBytes), ['512 B', '4.3 KB', '2.50 MB']);
  const html = renderToStaticMarkup(React.createElement(ResultView, { result: {
    operation: 'lookup_rows', column_roles: { 'Roll No': 'identifier', 'Student Code': 'identifier', Marks: 'numeric' },
    table: { columns: ['Roll No', 'Student Code', 'Marks'], rows: [{ 'Roll No': 734512809, 'Student Code': '0042', Marks: 12000 }] },
  } }));
  assert.match(html, /<span>734512809<\/span>/);
  assert.match(html, /<span>0042<\/span>/);
  assert.match(html, /<span>12,000<\/span>/);
});

const loadWarmup = (apiExports) => loadModule('warmup.ts', { './api': apiExports });

const VALID_HEALTH = {
  status: 'ok',
  ai: { server_configured: false, byok_allowed: false, server_providers: [], providers: [] },
  limits: { max_upload_mb: 10, max_rows: 200000, max_columns: 300, session_ttl_minutes: 60, supported_extensions: ['.csv'] },
};

test('warmup deduplicates concurrent and repeat calls and caches readiness', async () => {
  const { ApiError } = client(async () => ({ ok: true, json: async () => ({}) }));
  const { createWarmupController } = loadWarmup({ api: { health: async () => VALID_HEALTH }, ApiError });

  let calls = 0;
  let resolveHealth;
  const ctrl = createWarmupController(() => {
    calls += 1;
    return new Promise((resolve) => { resolveHealth = resolve; });
  });

  assert.equal(ctrl.getSnapshot().status, 'idle');
  const p1 = ctrl.ensure();
  const p2 = ctrl.ensure();
  assert.equal(calls, 1);
  assert.equal(ctrl.getSnapshot().status, 'loading');

  resolveHealth(VALID_HEALTH);
  const [s1, s2] = await Promise.all([p1, p2]);
  assert.equal(s1.status, 'ready');
  assert.equal(s2.status, 'ready');
  assert.equal(s1.health.limits.max_upload_mb, 10);

  // Navigating back to EDAgent after readiness completes should not refetch.
  const s3 = await ctrl.ensure();
  assert.equal(calls, 1);
  assert.equal(s3.status, 'ready');
});

test('warmup transitions cleanly on timeout/error and recovers on retry', async () => {
  const { api, ApiError } = client((_url, { signal }) => new Promise((_resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
  }));
  const { createWarmupController } = loadWarmup({ api, ApiError });

  let attempt = 0;
  const ctrl = createWarmupController(() => {
    attempt += 1;
    if (attempt === 1) return api.health({ timeoutMs: 10 });
    return Promise.resolve(VALID_HEALTH);
  });

  const failed = await ctrl.ensure();
  assert.equal(failed.status, 'error');
  assert.equal(failed.errorCode, 'timeout');
  assert.match(failed.error, /took too long/i);

  // Ensure repeat ensure() does not auto-spam failed requests until Retry is clicked.
  const stillFailed = await ctrl.ensure();
  assert.equal(attempt, 1);
  assert.equal(stillFailed.status, 'error');

  const recovered = await ctrl.retry();
  assert.equal(attempt, 2);
  assert.equal(recovered.status, 'ready');
  assert.equal(recovered.error, null);
  assert.equal(recovered.health.status, 'ok');
});

test('warmup rejects malformed health payloads instead of marking ready', async () => {
  const { ApiError } = client(async () => ({ ok: true, json: async () => ({}) }));
  const { createWarmupController } = loadWarmup({ api: { health: async () => ({}) }, ApiError });

  const ctrl = createWarmupController(async () => ({ unexpected: true }));
  const res = await ctrl.ensure();
  assert.equal(res.status, 'error');
  assert.equal(res.errorCode, 'invalid_health');
});

test('the EDAgent heading is the same before and after a dataset is opened', () => {
  const { EDAgentHeader } = loadModule('EDAgentStatus.tsx', { './api': {} });
  const health = { ai: { providers: [], server_configured: false, byok_allowed: false } };
  const html = renderToStaticMarkup(React.createElement(EDAgentHeader, { health }));
  assert.match(html, /<h1[^>]*sm:text-5xl[^>]*>EDAgent<\/h1>/);
  assert.match(html, /general-purpose exploratory-analysis assistant/);
  assert.match(html, /API connected/);
  assert.equal(EDAgentHeader.length, 1); // one shared form, with no compact variant
  const page = readFileSync(new URL('../src/edagent/EDAgentPage.tsx', import.meta.url), 'utf8');
  assert.equal([...page.matchAll(/<EDAgentHeader[^>]*>/g)].map((m) => m[0]).join(), '<EDAgentHeader health={health} />');
});

test('cleaning is previewed, applied by preview id and reset only with confirmation', async () => {
  const calls = [];
  const { api } = client(async (url, init) => {
    calls.push([new URL(url).pathname, JSON.parse(init.body)]);
    return { ok: true, json: async () => ({}) };
  });
  const steps = [{ operation: 'drop_duplicates', params: { keep: 'first' } }];
  await api.previewSteps('s', steps);
  await api.applyPreview('s', 'p1', false);
  await api.history('s', 'undo', 3);
  await api.history('s', 'reset', 4);
  assert.deepEqual(calls, [
    ['/api/sessions/s/transforms/preview', { steps }],
    ['/api/sessions/s/transforms/apply', { preview_id: 'p1', acknowledge: false }],
    ['/api/sessions/s/transforms/undo', { data_version: 3, confirm: false }],
    ['/api/sessions/s/transforms/reset', { data_version: 4, confirm: true }],
  ]);
});

test('a saved copy keeps the cleaning steps and the file they belong to, never cleaned rows', () => {
  const { recipeOf } = loadModule('workspace.ts', { './api': {} });
  const session = { overview: { column_info: [] }, results: [], source_sha256: 'abc',
    cleaning: { batches: [[{ operation: 'drop_duplicates', params: {} }]] } };
  const recipe = JSON.parse(JSON.stringify(recipeOf(session)));
  assert.deepEqual(recipe.cleaning, session.cleaning.batches);
  assert.equal(recipe.source_sha256, 'abc');
  assert.equal('rows' in recipe, false);
  assert.equal(recipeOf({ ...session, cleaning: null }).cleaning, undefined);
});


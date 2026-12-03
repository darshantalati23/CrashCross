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
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;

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

function renderChat(health, session = { results: [], overview: { kinds: {}, column_info: [] } }) {
  const require = createRequire(import.meta.url);
  const chatSource = readFileSync(new URL('../src/edagent/Chat.tsx', import.meta.url), 'utf8');
  const chatCode = ts.transpileModule(chatSource, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  const context = { exports: {}, require: (name) => {
    if (name === './api' || name === './ResultView') return {};
    if (name === '../components/ui') return Object.fromEntries(
      ['Badge', 'Callout', 'Disclosure', 'ErrorNote'].map((name) => [name, ({ children }) => React.createElement('div', null, children)]),
    );
    return require(name);
  } };
  vm.runInNewContext(chatCode, context);
  return renderToStaticMarkup(React.createElement(context.exports.Chat, { session, health, onResultsChange() {} }));
}

test('Gemini presets and the requested default render without discovery', () => {
  const html = renderChat({ ai: { server_configured: true, byok_allowed: false,
      providers: [{ id: 'gemini', label: 'Google Gemini', server_configured: true }] } },
  );
  assert.match(html, /value="gemini-3.1-flash-lite" selected=""/);
  assert.match(html, /value="gemini-3.5-flash-lite"/);
  assert.match(html, /value="gemini-3-flash-preview"/);
});

test('supported local prompts render without a provider and avoid identifiers', () => {
  const html = renderChat({ ai: { providers: [], server_configured: false, byok_allowed: false } }, {
    results: [], overview: { rows: 3, kinds: { identifier: ['Record ID'], numeric: ['Revenue'] }, column_info: [] },
  });
  assert.match(html, /Show a histogram of Revenue/);
  assert.match(html, /id="chat-q"[^>]*placeholder="Ask about this dataset"/);
  assert.doesNotMatch(html, /disabled=""[^>]*>Dataset overview|Provider settings|histogram of Record ID/);
});

test('a lookup renders identifier digits verbatim and groups measurement digits', () => {
  const require = createRequire(import.meta.url);
  const source = readFileSync(new URL('../src/edagent/ResultView.tsx', import.meta.url), 'utf8');
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  const context = { exports: {}, require: (name) => {
    if (name === '../components/Plot') return {};
    if (name === '../components/ui') return {
      DataTable: ({ rows, columns }) => React.createElement('div', null, columns.map((c) =>
        React.createElement('span', { key: c.key }, c.format(rows[0][c.key])))),
    };
    return require(name);
  } };
  vm.runInNewContext(code, context);
  const html = renderToStaticMarkup(React.createElement(context.exports.ResultView, { result: {
    operation: 'lookup_rows', column_roles: { 'Roll No': 'identifier', 'Student Code': 'identifier', Marks: 'numeric' },
    table: { columns: ['Roll No', 'Student Code', 'Marks'], rows: [{ 'Roll No': 734512809, 'Student Code': '0042', Marks: 12000 }] },
  } }));
  assert.match(html, /<span>734512809<\/span>/);
  assert.match(html, /<span>0042<\/span>/);
  assert.match(html, /<span>12,000<\/span>/);
});

function loadWarmup(apiExports) {
  const require = createRequire(import.meta.url);
  const warmupSource = readFileSync(new URL('../src/edagent/warmup.ts', import.meta.url), 'utf8');
  const warmupCode = ts.transpileModule(warmupSource, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const context = {
    exports: {},
    require: (name) => (name === './api' ? apiExports : require(name)),
  };
  vm.runInNewContext(warmupCode, context);
  return context.exports;
}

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

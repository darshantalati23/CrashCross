import assert from 'node:assert/strict';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { buildSync } from 'esbuild';

let lastReplies;
globalThis.self = { postMessage: (message) => lastReplies.push(message) };
const { outputFiles: [worker] } = buildSync({
  entryPoints: [fileURLToPath(new URL('../src/edagent/projection.worker.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm', platform: 'browser',
});
await import(`data:text/javascript;base64,${Buffer.from(worker.contents).toString('base64')}`);

async function run(parts, options = {}) {
  lastReplies = [];
  await self.onmessage({ data: {
    file: new File(parts, 'records.csv'), delimiter: ',', maxRows: 100_000, maxBytes: 10 * 1024 * 1024,
    ...options,
  } });
  return lastReplies.at(-1);
}

test('projection selects records by column position and preserves quoted values, Unicode and missing cells', async () => {
  // The multibyte value crosses the worker's 256 KiB read boundary.
  const prefix = 'Code,Note,Skip\r\n' + '0002,x,unused\r\n'.repeat(15_000);
  const fill = '0002,x,' + 'a'.repeat(256 * 1024 - 1 - prefix.length - 9) + '\r\n';
  const parts = [prefix, fill, 'é,"has ""quotes""\r\nand a comma,",unused\r\n,,has data\r\n'];
  const preview = await run(parts);
  assert.deepEqual(preview, { type: 'columns', names: ['Code', 'Note', 'Skip'] });
  const projected = await run(parts, { columns: [0, 1] });
  assert.equal(projected.type, 'ready', projected.message);
  assert.equal(projected.rows, 15_003);
  const extract = await projected.file.text();
  assert.ok(extract.startsWith('Code,Note\n0002,x\n'));
  assert.ok(extract.endsWith('é,"has ""quotes""\r\nand a comma,"\n"",""\n'));
  assert.ok(!extract.includes('unused'));
});

test('projection refuses malformed records and oversized results without returning an extract', async () => {
  const malformed = await run(['A,B\n1,2,3'], { columns: [0] });
  assert.equal(malformed.type, 'error');
  const rows = await run(['A,B\n1,2\n3,4'], { columns: [0], maxRows: 1 });
  assert.match(rows.message, /record limit/);
  const bytes = await run(['A,B\nabcdef,x'], { columns: [0], maxBytes: 4 });
  assert.match(bytes.message, /upload limit/);
  const invalid = await run([new Uint8Array([65, 44, 66, 10, 255, 44, 50])], { columns: [0] });
  assert.equal(invalid.type, 'error');
});

// External integration check: run the real projection worker on a large source CSV that is NOT in the repository.
//
//   node web/scripts/check-projection-source.mjs PATH_TO.csv [OUTPUT_DIR]
//
// For each selection it reports rows, bytes and time, then asks scripts/verify_projection_extract.py (an independent,
// strict csv reader) to compare every selected value of every record. These are Node worker-harness timings, not
// browser or Render measurements.
import { spawnSync } from 'node:child_process';
import { mkdirSync, openAsBlob, writeFileSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createReadStream } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSync } from 'esbuild';

const [source, outDir = path.join(tmpdir(), 'crashcross-projection-check')] = process.argv.slice(2);
if (!source) { console.error('usage: check-projection-source.mjs SOURCE.csv [OUTPUT_DIR]'); process.exit(2); }
mkdirSync(outDir, { recursive: true });

let replies;
globalThis.self = { postMessage: (message) => replies.push(message) };
const { outputFiles: [worker] } = buildSync({
  entryPoints: [fileURLToPath(new URL('../src/edagent/projection.worker.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm', platform: 'browser',
});
await import(`data:text/javascript;base64,${Buffer.from(worker.contents).toString('base64')}`);

const blob = await openAsBlob(source);
const file = new File([blob], path.basename(source));
// The same limits the deployed API reports: 1,000,000 records, 1,500,000 cells, 10 MiB extract.
const LIMITS = { rows: 1_000_000, cells: 1_500_000, bytes: 10 * 1024 * 1024 };
const send = async (columns) => {
  replies = [];
  const started = performance.now();
  await self.onmessage({ data: { file, delimiter: ',', columns,
    maxRows: Math.min(LIMITS.rows, Math.floor(LIMITS.cells / (columns?.length || 1))), maxBytes: LIMITS.bytes } });
  const terminal = replies.filter((reply) => reply.type !== 'progress');
  return { reply: terminal.at(-1), terminalCount: terminal.length, seconds: (performance.now() - started) / 1000 };
};

const sha = await new Promise((resolve) => {
  const hash = createHash('sha256');
  createReadStream(source).on('data', (chunk) => hash.update(chunk)).on('end', () => resolve(hash.digest('hex')));
});
console.log(JSON.stringify({ source: path.basename(source), bytes: statSync(source).size, sha256: sha }));

const { reply: preview } = await send(undefined);
const names = preview.names;
console.log(JSON.stringify({ header_columns: names.length }));

const SIX = ['CRASH_MONTH', 'DAY_OF_WEEK', 'TIME_OF_DAY', 'HOUR_OF_DAY', 'ILLUMINATION', 'WEATHER'];
const SELECTIONS = {
  one_column: ['CRASH_MONTH'],
  five_columns: SIX.filter((name) => name !== 'HOUR_OF_DAY'),
  six_columns: SIX,
  seven_columns: [...SIX, '_id'],
};
let failed = false;
for (const [label, selected] of Object.entries(SELECTIONS)) {
  const columns = selected.map((name) => names.indexOf(name)).sort((a, b) => a - b);
  const { reply, terminalCount, seconds } = await send(columns);
  const line = { label, selected: selected.length, seconds: Number(seconds.toFixed(1)), terminal_messages: terminalCount, reply: reply.type };
  if (reply.type === 'ready') {
    const target = path.join(outDir, `${label}.csv`);
    writeFileSync(target, Buffer.from(await reply.file.arrayBuffer()));
    // Python compares in header order of the extract, which is the source order of the chosen indexes.
    const ordered = columns.map((index) => names[index]);
    const check = spawnSync('python', ['-I', fileURLToPath(new URL('../../scripts/verify_projection_extract.py', import.meta.url)), source, target, ...ordered], { encoding: 'utf8' });
    Object.assign(line, JSON.parse(check.stdout || '{}'));
    failed ||= check.status !== 0;
  } else {
    Object.assign(line, { code: reply.code, message: reply.message });
  }
  console.log(JSON.stringify(line));
}
process.exit(failed ? 1 : 0);

import assert from 'node:assert/strict';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { buildSync } from 'esbuild';

// Runs the real worker bundle (not a simplified parser) against small deterministic fixtures.
let replies;
globalThis.self = { postMessage: (message) => replies.push(message) };
const { outputFiles: [worker] } = buildSync({
  entryPoints: [fileURLToPath(new URL('../src/edagent/projection.worker.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm', platform: 'browser',
});
await import(`data:text/javascript;base64,${Buffer.from(worker.contents).toString('base64')}`);

const CHUNK = 256 * 1024;

/** Whole short records totalling exactly `length` characters, so a boundary can be placed precisely. */
function padding(length, ending = '\n') {
  let text = '';
  while (length - text.length > 200) text += 'x,' + 'a'.repeat(96) + ending;
  const rest = length - text.length;
  return text + 'x,' + 'a'.repeat(rest - 2 - ending.length) + ending;
}

/** Run the worker and return its single terminal reply. A second terminal message is a failure of its own. */
async function run(parts, options = {}) {
  replies = [];
  await self.onmessage({ data: {
    file: new File(parts, 'records.csv'), delimiter: ',', maxRows: 100_000, maxBytes: 10 * 1024 * 1024,
    ...options,
  } });
  const terminal = replies.filter((reply) => reply.type !== 'progress');
  assert.equal(terminal.length, 1, `expected one terminal message, got ${JSON.stringify(terminal.map((r) => r.type))}`);
  return terminal[0];
}

/** An independent quote-aware reader, so expected values do not depend on the parser under test. */
function records(text) {
  const out = [];
  let row = [''];
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { row[row.length - 1] += '"'; i++; } else if (c === '"') quoted = false; else row[row.length - 1] += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') row.push('');
    else if (c === '\n') { out.push(row); row = ['']; } else row[row.length - 1] += c;
  }
  if (row.length > 1 || row[0] !== '') out.push(row);
  return out;
}

async function extract(parts, columns, options = {}) {
  const reply = await run(parts, { columns, ...options });
  assert.equal(reply.type, 'ready', reply.message);
  return { rows: reply.rows, table: records(await reply.file.text()) };
}

test('a CRLF header followed by LF records keeps every record', async () => {
  const { rows, table } = await extract(['A,B\r\n1,x\n3,y\n'], [0, 1]);
  assert.equal(rows, 2);
  assert.deepEqual(table, [['A', 'B'], ['1', 'x'], ['3', 'y']]);
});

test('an LF header followed by CRLF records never leaves a carriage return in a value', async () => {
  const { table } = await extract(['A,B\n1,2\r\n3,4\r\n'], [0, 1]);
  assert.deepEqual(table, [['A', 'B'], ['1', '2'], ['3', '4']]);
});

test('mixed CRLF, LF and CR terminators are all record boundaries', async () => {
  const { rows, table } = await extract(['A,B\r\n1,2\n3,4\r5,6\r\n7,8\n'], [0, 1]);
  assert.equal(rows, 4);
  assert.deepEqual(table.slice(1), [['1', '2'], ['3', '4'], ['5', '6'], ['7', '8']]);
});

test('consistently LF and consistently CRLF files give identical extracts', async () => {
  const lf = await extract(['A,B\n1,2\n3,4\n'], [1]);
  const crlf = await extract(['A,B\r\n1,2\r\n3,4\r\n'], [1]);
  assert.deepEqual(lf.table, crlf.table);
});

test('a CRLF pair split across the 256 KiB chunk boundary is one terminator, not an empty record', async () => {
  // The CR is the last byte of the first chunk and the LF is the first byte of the second.
  const head = 'A,B\n' + padding(CHUNK - 4).slice(0, -1);
  const text = head + '\r\n1,2\n';
  assert.equal(text.indexOf('\r'), CHUNK - 1);
  const { rows, table } = await extract([text], [0, 1]);
  assert.equal(rows, text.split('\n').length - 2);
  assert.deepEqual(table.at(-1), ['1', '2']);
  assert.ok(table.every((row) => row.length === 2 && !row[1].includes('\r')));
});

test('quoted line breaks, doubled quotes and commas survive, whichever terminator the file uses', async () => {
  const body = 'A,B,C\r\n"line one\r\nline two",x\n"a,b","say ""hi""",z\n';
  const { table } = await extract([body.replace('x\n', 'x,c\n')], [0, 1]);
  assert.deepEqual(table[1], ['line one\r\nline two', 'x']);
  assert.deepEqual(table[2], ['a,b', 'say "hi"']);
  const lfInside = await extract(['A,B\n"first\nsecond",y\n'], [0, 1]);
  assert.deepEqual(lfInside.table[1], ['first\nsecond', 'y']);
});

test('multibyte characters crossing a chunk boundary stay intact and leading zeros survive', async () => {
  const prefix = 'Code,Note,Skip\r\n' + '0002,x,unused\r\n'.repeat(15_000);
  const fill = '0002,x,' + 'a'.repeat(CHUNK - 1 - prefix.length - 9) + '\r\n';
  const parts = [prefix, fill, 'é,"has ""quotes""\r\nand a comma,",unused\r\n,,has data\r\n'];
  assert.deepEqual(await run(parts), { type: 'columns', names: ['Code', 'Note', 'Skip'] });
  const { rows, table } = await extract(parts, [0, 1]);
  assert.equal(rows, 15_003);
  assert.deepEqual(table[1], ['0002', 'x']);
  assert.deepEqual(table.at(-2), ['é', 'has "quotes"\r\nand a comma,']);
  assert.deepEqual(table.at(-1), ['', '']);
  // Force the 2-byte character itself to straddle the boundary: its first byte is the last byte of chunk one.
  const lead = 'A,B\n' + padding(CHUNK - 1 - 4);
  assert.equal(new TextEncoder().encode(lead).length, CHUNK - 1);
  const straddle = await extract([lead + 'é,z\n'], [0]);
  assert.equal(straddle.table.at(-1)[0], 'é');
});

test('selected columns keep the order given, empty cells and records whose selected values are all missing', async () => {
  const { rows, table } = await extract(['A,B,C\n1,,3\n,,\n,2,\n'], [2, 0]);
  assert.equal(rows, 3);
  assert.deepEqual(table, [['C', 'A'], ['3', '1'], ['', ''], ['', '']]);
  const single = await extract(['A,B\n,1\n2,3\n'], [0]);
  assert.deepEqual(single.table, [['A'], [''], ['2']]);
});

test('duplicate header names are kept as separate positions', async () => {
  const { table } = await extract(['x,x,y\n1,2,3\n'], [0, 1]);
  assert.deepEqual(table, [['x', 'x'], ['1', '2']]);
});

test('a header-only preview succeeds even when a later record is bad', async () => {
  assert.deepEqual(await run(['A,B\n1\n']), { type: 'columns', names: ['A', 'B'] });
});

test('a byte order mark is not part of the first column name', async () => {
  assert.deepEqual(await run(['﻿A,B\n1,2\n']), { type: 'columns', names: ['A', 'B'] });
});

test('harmless trailing empty fields are ignored; named fields keep their positions', async () => {
  const { table } = await extract(['A,B\n1,2,\n3,4,,\n'], [0, 1]);
  assert.deepEqual(table, [['A', 'B'], ['1', '2'], ['3', '4']]);
});

test('a non-empty surplus field is rejected with its data-record ordinal and without echoing the value', async () => {
  const reply = await run(['A,B\n1,2\n3,4,secretvalue\n'], { columns: [0] });
  assert.equal(reply.code, 'surplus_fields');
  assert.match(reply.message, /[Dd]ata record 2/);
  assert.ok(!reply.message.includes('secretvalue'));
});

test('a short record is rejected rather than shifted or padded', async () => {
  const reply = await run(['A,B,C\n1,2,3\n4,5\n'], { columns: [0] });
  assert.equal(reply.code, 'missing_fields');
  assert.match(reply.message, /[Dd]ata record 2/);
});

test('malformed quoting is reported as such and never skipped', async () => {
  for (const body of ['A,B\n1,"never closed\n2,3\n', 'A,B\n1,"ab"c\n', 'A,B\n1,x"y"\n']) {
    const reply = await run([body], { columns: [0, 1] });
    assert.equal(reply.type, 'error', body);
    assert.equal(reply.code, 'quoting', body);
  }
});

test('invalid UTF-8, UTF-16 and null characters are distinct, privacy-safe errors', async () => {
  const bad = await run([new Uint8Array([65, 44, 66, 10, 255, 44, 50])], { columns: [0] });
  assert.equal(bad.code, 'encoding');
  assert.match(bad.message, /UTF-8/);
  const utf16 = await run([new Uint8Array([0xff, 0xfe, 65, 0, 44, 0, 66, 0])], { columns: [0] });
  assert.equal(utf16.code, 'encoding');
  assert.match(utf16.message, /UTF-16/);
  const nul = await run(['A,B\n1,x\0y\n'], { columns: [0] });
  assert.equal(nul.code, 'null_character');
});

test('the wrong delimiter is identified instead of reporting one huge column', async () => {
  const reply = await run(['a;b\n1;2\n']);
  assert.equal(reply.code, 'delimiter');
  assert.match(reply.message, /semicolon/);
  assert.deepEqual(await run(['a;b\n1;2\n'], { delimiter: ';' }), { type: 'columns', names: ['a', 'b'] });
});

test('capacity errors are not reported as malformed files', async () => {
  const rows = await run(['A,B\n1,2\n3,4\n5,6'], { columns: [0], maxRows: 2 });
  assert.equal(rows.code, 'record_limit');
  assert.match(rows.message, /more than 2 data records/);
  const bytes = await run(['A,B\nabcdef,x'], { columns: [0], maxBytes: 4 });
  assert.equal(bytes.code, 'extract_size');
  const wide = await run(['A,B,C,D\n1,2,3,4'], { columns: [0], maxRows: 10 });
  assert.equal(wide.type, 'ready');
  const huge = await run([`${'h,'.repeat(1000)}h\n`]);
  assert.equal(huge.code, 'column_limit');
  const oversized = await run(['A,B\n' + 'z'.repeat(129 * 1024) + ',1\n'], { columns: [0] });
  assert.equal(oversized.code, 'record_size');
});

test('exactly maxRows records is accepted and one more is refused', async () => {
  assert.equal((await run(['A\n1\n2\n3'], { columns: [0], maxRows: 3 })).rows, 3);
  assert.equal((await run(['A\n1\n2\n3\n4'], { columns: [0], maxRows: 3 })).code, 'record_limit');
});

test('empty input and header-only files get specific messages', async () => {
  assert.equal((await run(['A,B\n'], { columns: [0] })).code, 'empty');
  assert.equal((await run([''])).code, 'empty');
});

test('a failure produces exactly one error and no extract', async () => {
  const reply = await run(['A,B\n' + '1,2\n'.repeat(5000) + '1\n' + '1,2\n'.repeat(5000)], { columns: [0] });
  assert.equal(reply.type, 'error');
  assert.ok(!replies.some((message) => message.type === 'ready'));
});

test('blank lines: ignored between records, kept as an empty value in a one-column file', async () => {
  assert.equal((await extract(['A,B\n1,2\n\n3,4\n'], [0])).rows, 2);
  const single = await extract(['A\n1\n\n3\n'], [0]);
  assert.equal(single.rows, 3);
  assert.deepEqual(single.table, [['A'], ['1'], [''], ['3']]);
  // A long run of blank lines is not an oversized record.
  assert.equal((await extract(['A,B\n1,2\n' + '\n'.repeat(600_000)], [0])).rows, 1);
});

test('a selected column that is not in the file is an error, not an empty column', async () => {
  assert.equal((await run(['A,B\n1,2\n'], { columns: [0, 5] })).code, 'unreadable');
});

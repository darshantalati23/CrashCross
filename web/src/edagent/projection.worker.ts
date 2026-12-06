import { parse } from 'csv-parse/browser/esm';

export interface ProjectionRequest {
  file: File;
  delimiter: string;
  columns?: number[];
  maxRows: number;
  maxBytes: number;
}

/** Categories the worker can actually determine. Timeout and cancellation belong to the page, which owns the worker. */
export type ProjectionErrorCode =
  | 'encoding' | 'delimiter' | 'null_character' | 'missing_fields' | 'surplus_fields' | 'quoting'
  | 'record_size' | 'column_limit' | 'record_limit' | 'extract_size' | 'empty' | 'unreadable';

export type ProjectionReply =
  | { type: 'columns'; names: string[] }
  | { type: 'progress'; fraction: number; rows: number }
  | { type: 'ready'; file: File; rows: number }
  | { type: 'error'; code: ProjectionErrorCode; message: string };

const CHUNK = 256 * 1024;
const MAX_SOURCE_COLUMNS = 1000;
const encode = new TextEncoder();
const cell = (value: string) => value === '' || /[,"\r\n]/.test(value)
  ? `"${value.replaceAll('"', '""')}"`
  : value;

/** An error whose message is written for the person, never copied from the parser (which may quote cell values). */
class ProjectionError extends Error {
  constructor(readonly code: ProjectionErrorCode, message: string) { super(message); }
}

// The browser distribution supplies a streams polyfill. These are the members the worker uses.
interface CsvInfo { bytes: number; lines: number; records: number }
interface CsvStream {
  on(event: 'error', callback: (error: Error & { code?: string; lines?: number; records?: number }) => void): void;
  on(event: 'data', callback: (data: { record: string[]; info: CsvInfo }) => void): void;
  on(event: 'end', callback: () => void): void;
  write(text: string, callback: () => void): void;
  end(text: string): void;
  destroy?(): void;
}

const plural = (n: number) => n.toLocaleString('en-US');
/** Header is record 1, so data record N has parser ordinal N + 1. Lines can differ from records in quoted multiline fields. */
const place = (records: number, lines?: number) =>
  `data record ${plural(Math.max(1, records - 1))}${lines ? ` (the record ends on line ${plural(lines)})` : ''}`;

const sentence = (text: string) => text[0].toUpperCase() + text.slice(1);

/** Turn a parser failure into one of our categories. Only the error code, record and line counters are used. */
function describe(error: Error & { code?: string; lines?: number; records?: number }): ProjectionError {
  if (error instanceof ProjectionError) return error;
  // csv-parse reports `records` as the number already completed, so the failing record is the next one.
  const where = error.records !== undefined ? ` Near ${place(error.records + 1, error.lines)}.` : '';
  switch (error.code) {
    case 'CSV_QUOTE_NOT_CLOSED': case 'INVALID_OPENING_QUOTE': case 'CSV_INVALID_CLOSING_QUOTE':
    case 'CSV_NON_TRIMABLE_CHAR_AFTER_CLOSING_QUOTE':
      return new ProjectionError('quoting', `A quoted field is malformed (an unclosed or misplaced double quote).${where} Fix the quoting in the source file; records are never skipped.`);
    case 'CSV_MAX_RECORD_SIZE':
      return new ProjectionError('record_size', `A record is larger than the supported 128 KiB.${where} Check the delimiter and quoting.`);
    default:
      return new ProjectionError('unreadable', `The file could not be read as delimited text.${where} Check the delimiter and quoting.`);
  }
}

/** A single-column header that contains another common delimiter almost always means the wrong delimiter was chosen. */
function wrongDelimiter(header: string[], delimiter: string) {
  if (header.length !== 1) return undefined;
  const names: Record<string, string> = { ',': 'comma', ';': 'semicolon', '\t': 'tab', '|': 'pipe' };
  const other = Object.keys(names).find((candidate) => candidate !== delimiter && header[0].includes(candidate));
  return other && names[other];
}

/** Strict record widths: nothing is padded, shifted or dropped unless the extra fields are demonstrably empty. */
function checkWidthFactory(getWidth: () => number) {
  return (record: string[], info: CsvInfo) => {
    const width = getWidth();
    if (record.length < width) throw new ProjectionError('missing_fields', `${sentence(place(info.records, info.lines))} has ${plural(record.length)} fields but the header has ${plural(width)}. Records with missing fields are rejected rather than guessed.`);
    // Extra empty fields (a trailing delimiter) are harmless and the named fields keep their positions. A value is never dropped.
    if (record.length > width && record.slice(width).some((value) => value !== '')) {
      throw new ProjectionError('surplus_fields', `${sentence(place(info.records, info.lines))} has ${plural(record.length)} fields, more than the ${plural(width)} named in the header, and an extra field is not empty. Check the delimiter and quoting.`);
    }
  };
}

self.onmessage = async ({ data }: MessageEvent<ProjectionRequest>) => {
  const { file, delimiter, columns, maxRows, maxBytes } = data;
  const decoder = new TextDecoder('utf-8', { fatal: true });
  const parser = parse({
    delimiter, bom: true, info: true, max_record_size: 128 * 1024,
    // Name every terminator, longest first, so the header's style never decides how later records end. Splitting a CR LF
    // pair across two chunks is handled by the parser. Quoted fields keep their own line breaks untouched.
    record_delimiter: ['\r\n', '\n', '\r'],
    // Record widths are checked below so that each failure can be named. Without this the parser raises one generic code.
    relax_column_count: true,
  }) as unknown as CsvStream;
  const parts: Uint8Array[] = [];
  let width = 0;
  let rows = 0;
  let bytes = 0;
  let characters = 0;
  let lastRecordEnd = 0;
  let pending: string[] = [];
  let finished = false; // a header-only preview or any failure stops further parsing
  let settled = false; // exactly one terminal message is ever sent
  let failure: ProjectionError | undefined;

  const send = (reply: ProjectionReply) => {
    if (settled) return;
    if (reply.type !== 'progress') settled = true;
    self.postMessage(reply);
  };
  const fail = (error: Error) => { failure ??= describe(error); finished = true; };
  const flush = () => {
    const part = encode.encode(pending.join(''));
    bytes += part.byteLength;
    if (bytes > maxBytes) throw new ProjectionError('extract_size', `The selected columns produce an extract larger than the ${Math.round(maxBytes / 1048576)} MiB upload limit. Select fewer columns.`);
    if (part.length) parts.push(part);
    pending = [];
    characters = 0;
  };

  const checkWidth = checkWidthFactory(() => width);
  const ended = new Promise<void>((resolve) => {
    parser.on('end', resolve);
    parser.on('error', (error) => { fail(error); resolve(); });
  });

  const addRecord = ({ record, info }: { record: string[]; info: CsvInfo }) => {
    if (finished) return;
    lastRecordEnd = info.bytes;
    // A blank line is not a record, except in a one-column file where it is an empty value that must not vanish.
    if (record.length === 1 && record[0] === '' && width !== 1) return;
    if (!width) {
      width = record.length;
      if (width > MAX_SOURCE_COLUMNS) throw new ProjectionError('column_limit', `Selected-column import supports up to ${plural(MAX_SOURCE_COLUMNS)} source columns; the header has ${plural(width)}. Check the delimiter.`);
      const other = wrongDelimiter(record, delimiter);
      if (other) throw new ProjectionError('delimiter', `The header was read as one column but contains a ${other} character. Choose the matching delimiter and read the column names again.`);
      if (columns?.some((index) => !(index >= 0 && index < width))) throw new ProjectionError('unreadable', 'A selected column does not exist in this file. Read the column names again.');
      if (!columns) {
        send({ type: 'columns', names: record });
        finished = true;
        return;
      }
      // Otherwise the header is written like any other record, so selected names stay with their values.
    } else if (columns) {
      if (++rows > maxRows) throw new ProjectionError('record_limit', `This file has more than ${plural(maxRows)} data records, the limit for ${columns.length} selected column${columns.length === 1 ? '' : 's'}. Select fewer columns.`);
      checkWidth(record, info);
    }
    if (!columns) return;
    const line = columns.map((index) => cell(record[index])).join(',') + '\n';
    pending.push(line);
    characters += line.length;
    if (characters >= CHUNK || pending.length >= 4096) flush();
  };
  parser.on('data', (item) => {
    try { addRecord(item); } catch (error) { fail(error as Error); }
  });

  try {
    // A UTF-16 byte order mark would otherwise surface as a vague decoding or null-character failure.
    const head = new Uint8Array(await file.slice(0, 2).arrayBuffer());
    if ((head[0] === 0xff && head[1] === 0xfe) || (head[0] === 0xfe && head[1] === 0xff)) {
      throw new ProjectionError('encoding', 'This file is UTF-16. Selected-column import reads UTF-8 only; save it as CSV UTF-8 and try again.');
    }
    for (let offset = 0; offset < file.size && !finished; offset += CHUNK) {
      const chunk = new Uint8Array(await file.slice(offset, offset + CHUNK).arrayBuffer());
      let decoded: string;
      try {
        // Streaming the decoder keeps multibyte characters that cross a chunk boundary intact.
        decoded = decoder.decode(chunk, { stream: true });
      } catch {
        throw new ProjectionError('encoding', `The file is not valid UTF-8 (found within about bytes ${plural(offset)}–${plural(offset + chunk.length)}). Selected-column import reads UTF-8 only; re-save it as CSV UTF-8. Characters are never replaced.`);
      }
      // A NUL anywhere means a binary or UTF-16 file; one scan of the text avoids testing every field.
      if (decoded.includes('\0')) throw new ProjectionError('null_character', `The file contains a null character (within about bytes ${plural(offset)}–${plural(offset + chunk.length)}). It is probably binary or not UTF-8 text.`);
      // The write callback may never fire after an error, so race it against the parser's end or error.
      await Promise.race([new Promise<void>((resolve) => parser.write(decoded, resolve)), ended]);
      if (failure) throw failure;
      // The parser's character limit only counts fields. Also cap records made of empty delimiters.
      if (!finished && offset + chunk.length - lastRecordEnd > CHUNK * 2) throw new ProjectionError('record_size', 'A record is larger than the supported size. Check the delimiter and quoting.');
      if (columns) send({ type: 'progress', fraction: Math.min(1, (offset + chunk.length) / file.size), rows });
    }
    if (!finished) {
      try { parser.end(decoder.decode()); } catch {
        throw new ProjectionError('encoding', 'The file ends inside a UTF-8 character. Selected-column import reads UTF-8 only.');
      }
      await ended;
    }
    if (failure) throw failure;
    if (columns) {
      if (!width || !rows) throw new ProjectionError('empty', 'No data records were found after the header.');
      flush();
      send({ type: 'ready', file: new File(parts, file.name.replace(/\.[^.]+$/, '') + '.selected.csv', { type: 'text/csv' }), rows });
    } else if (!settled) {
      throw new ProjectionError('empty', 'No header was found in the file.');
    }
  } catch (error) {
    const known = describe(error as Error);
    send({ type: 'error', code: known.code, message: known.message });
  } finally {
    parser.destroy?.();
  }
};

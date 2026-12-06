import { parse } from 'csv-parse/browser/esm';

export interface ProjectionRequest {
  file: File;
  delimiter: string;
  columns?: number[];
  maxRows: number;
  maxBytes: number;
}

export type ProjectionReply =
  | { type: 'columns'; names: string[] }
  | { type: 'progress'; fraction: number; rows: number }
  | { type: 'ready'; file: File; rows: number }
  | { type: 'error'; message: string };

const send = (message: ProjectionReply) => self.postMessage(message);
const CHUNK = 256 * 1024;
const encode = new TextEncoder();
const cell = (value: string) => value === '' || /[,"\r\n]/.test(value)
  ? `"${value.replaceAll('"', '""')}"`
  : value;

// The browser distribution supplies a streams polyfill. These are the methods the worker uses.
interface CsvStream {
  on(event: 'error', callback: (error: Error) => void): void;
  on(event: 'data', callback: (data: { record: string[]; info: { bytes: number } }) => void): void;
  write(text: string): void;
  end(text: string): void;
}

self.onmessage = async ({ data }: MessageEvent<ProjectionRequest>) => {
  const { file, delimiter, columns, maxRows, maxBytes } = data;
  const decoder = new TextDecoder('utf-8', { fatal: true });
  const parser = parse({ delimiter, bom: true, skip_empty_lines: true, info: true, max_record_size: 128 * 1024 }) as unknown as CsvStream;
  const parts: Uint8Array[] = [];
  let width = 0;
  let rows = 0;
  let bytes = 0;
  let characters = 0;
  let lastRecordEnd = 0;
  let pending: string[] = [];
  let done = false;
  const flush = () => {
    const part = encode.encode(pending.join(''));
    bytes += part.byteLength;
    if (bytes > maxBytes) throw new Error('The selected columns still exceed the upload limit. Select fewer columns.');
    if (part.length) parts.push(part);
    pending = [];
    characters = 0;
  };

  let failure: Error | undefined;
  parser.on('error', (error: Error) => { failure = error; });
  parser.on('data', ({ record, info }) => {
    if (done) return;
    lastRecordEnd = info.bytes;
    if (!width) {
      width = record.length;
      if (width > 1000) throw new Error('Selected-column import supports up to 1,000 source columns.');
      if (!columns) {
        send({ type: 'columns', names: record });
        done = true;
        return;
      }
    } else {
      if (!columns || ++rows > maxRows) throw new Error('The selected columns exceed the record limit. Select fewer columns.');
    }
    if (!done && columns) {
      if (record.some((value) => value.includes('\0'))) throw new Error('The file contains a null character.');
      const line = columns.map((index) => cell(record[index])).join(',') + '\n';
      pending.push(line);
      characters += line.length;
      if (characters >= CHUNK || pending.length >= 4096) flush();
    }
  });

  try {
    for (let offset = 0; offset < file.size && !done; offset += CHUNK) {
      const chunk = new Uint8Array(await file.slice(offset, offset + CHUNK).arrayBuffer());
      // Streaming the decoder keeps multibyte characters that cross a chunk boundary intact.
      parser.write(decoder.decode(chunk, { stream: true }));
      if (failure) throw failure;
      // The parser's character limit only counts fields. Also cap records made of empty delimiters.
      if (!done && offset + chunk.length - lastRecordEnd > CHUNK * 2) throw new Error('A record exceeds the supported size.');
      if (columns) send({ type: 'progress', fraction: Math.min(1, (offset + chunk.length) / file.size), rows });
    }
    if (done) return;
    parser.end(decoder.decode());
    if (failure) throw failure;
    if (done) return;
    if (!width || !rows) throw new Error('No data records were found.');
    flush();
    send({ type: 'ready', file: new File(parts, file.name.replace(/\.[^.]+$/, '') + '.selected.csv', { type: 'text/csv' }), rows });
  } catch (error) {
    // Parser messages may include raw cell values. Keep malformed private records out of the UI.
    const message = error instanceof Error && !('code' in error) && !(error instanceof TypeError)
      ? error.message : 'The file is malformed, has inconsistent row widths, or is not UTF-8. Check the delimiter and encoding.';
    send({ type: 'error', message });
  }
};

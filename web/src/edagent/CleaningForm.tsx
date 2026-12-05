/**
 * Manual cleaning: choose an operation, fill in its settings, preview. The form only builds the
 * step; every check and number comes from the server's preview.
 */
import { FormEvent, ReactNode, useState } from 'react';
import { ColumnInfo, Filter, SessionPayload, Step } from './api';
import { Condition, FilterEditor, fromFilters, toFilters } from './Filters';

const OPERATIONS: [string, string][] = [
  ['fill_missing', 'Fill missing values'], ['drop_missing', 'Remove rows with missing values'], ['drop_duplicates', 'Remove duplicate rows'],
  ['standardise_text', 'Tidy text and letter case'], ['replace_values', 'Replace or merge labels'], ['convert_type', 'Convert type'],
  ['rename_column', 'Rename a column'], ['select_columns', 'Keep, remove or reorder columns'], ['filter_rows', 'Remove or keep rows by condition'],
  ['derive_column', 'Create a column'], ['handle_outliers', 'Cap or remove unusual values'],
];
const CALCULATIONS: [string, string][] = [
  ['sum', 'Sum (add)'], ['difference', 'Difference (first − second)'], ['product', 'Product (multiply)'], ['ratio', 'Ratio (first ÷ second)'],
  ['percent', 'First as % of second'], ['mean', 'Average'], ['scale', 'Scale: × factor + offset'], ['round', 'Round'], ['bands', 'Numeric bands'],
];
const PAIRED = ['difference', 'ratio', 'percent'];
const SINGLE = ['scale', 'round', 'bands'];

type Params = Record<string, unknown>;

const isText = (c: ColumnInfo) => c.dtype === 'object' || c.dtype.startsWith('str');
const isNumber = (c: ColumnInfo) => /^u?int|^float/i.test(c.dtype);

function Field({ label, children, wide = false }: { label: string; children: ReactNode; wide?: boolean }) {
  return <label className={`flex min-w-0 flex-col gap-1 text-sm ${wide ? 'basis-full' : 'basis-44'}`}>
    <span className="font-semibold text-ink">{label}</span>{children}
  </label>;
}

function Select({ label, value, onChange, options, empty }: {
  label: string; value: string; onChange: (v: string) => void; options: [string, string][]; empty?: string;
}) {
  return <Field label={label}>
    <select className="input w-full" value={value} onChange={(e) => onChange(e.target.value)}>
      {empty !== undefined && <option value="">{empty}</option>}
      {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
    </select>
  </Field>;
}

const named = (columns: ColumnInfo[]): [string, string][] => columns.map((c) => [c.name, c.name]);

function Columns({ label, columns, chosen, onChange }: { label: string; columns: ColumnInfo[]; chosen: string[]; onChange: (next: string[]) => void }) {
  return <fieldset className="basis-full">
    <legend className="mb-1 text-sm font-semibold text-ink">{label}</legend>
    <div className="flex max-h-40 flex-wrap gap-x-4 gap-y-1.5 overflow-y-auto rounded-lg border border-paper-line p-2.5">
      {columns.map((c) => <label key={c.name} className="flex items-center gap-1.5 text-sm">
        <input type="checkbox" checked={chosen.includes(c.name)}
          onChange={(e) => onChange(e.target.checked ? [...chosen, c.name] : chosen.filter((n) => n !== c.name))} />
        <span className="break-all">{c.name}{c.missing > 0 && <span className="text-ink-faint"> · {c.missing.toLocaleString()} missing</span>}</span>
      </label>)}
      {!columns.length && <span className="text-sm text-ink-soft">No column qualifies.</span>}
    </div>
    {chosen.length > 1 && <p className="mt-1 text-xs text-ink-soft">Order chosen: {chosen.join(', ')}</p>}
  </fieldset>;
}

/** `seed` is a step to start from, such as a suggested fix that needs a decision. */
export function CleaningForm({ session, seed, onPreview }: { session: SessionPayload; seed?: Step; onPreview: (step: Step) => void }) {
  const columns = session.overview.column_info;
  const start = (seed?.params ?? {}) as Params;
  const text = (key: string) => (start[key] === undefined || start[key] === null ? '' : String(start[key]));
  const [operation, setOperation] = useState(seed?.operation ?? 'fill_missing');
  const [column, setColumn] = useState(text('column'));
  const [many, setMany] = useState<string[]>((start.columns as string[]) ?? []);
  const [choice, setChoice] = useState<Params>(start);
  const [conditions, setConditions] = useState<Condition[]>(start.filters ? fromFilters(start.filters as Filter[]) : []);
  const [strict, setStrict] = useState(false);
  const [pairs, setPairs] = useState<{ from: string; to: string }[]>(
    ((start.replacements as { from: unknown; to: unknown }[]) ?? [{ from: '', to: '' }]).map((p) => ({ from: String(p.from ?? ''), to: String(p.to ?? '') })));

  const value = (key: string, fallback = '') => (choice[key] === undefined || choice[key] === null ? fallback : String(choice[key]));
  const set = (key: string, next: unknown) => setChoice((c) => ({ ...c, [key]: next }));
  const info = columns.find((c) => c.name === column);
  const missing = columns.filter((c) => c.missing > 0);
  const numeric = columns.filter(isNumber);
  const method = value('method', info && isNumber(info) ? 'median' : 'mode');
  const calculation = value('operation', 'sum');
  const action = value('action', operation === 'handle_outliers' ? 'cap' : 'remove');
  const target = value('to', 'number');

  const choose = (next: string) => { setOperation(next); setColumn(''); setMany([]); setChoice({}); setConditions([]); setPairs([{ from: '', to: '' }]); };
  const number = (key: string) => (value(key).trim() === '' ? undefined : Number(value(key)));

  /** The step the form describes, or the reason it is not complete yet. */
  const build = (): Params | string => {
    const needColumn = column ? null : 'Choose a column.';
    switch (operation) {
      case 'fill_missing':
        if (needColumn) return needColumn;
        if (method === 'constant' && !value('value').trim()) return 'Enter the value to fill in.';
        if ((method === 'ffill' || method === 'bfill') && !value('order_by')) return 'Choose the column that gives the row order.';
        return { column, method, ...(method === 'constant' ? { value: value('value') } : {}),
          ...(method === 'ffill' || method === 'bfill' ? { order_by: value('order_by') } : {}) };
      case 'drop_missing':
        return many.length ? { columns: many, how: value('how', 'any') } : 'Choose at least one column.';
      case 'drop_duplicates':
        return { keep: value('keep', 'first'), ...(many.length ? { columns: many } : {}) };
      case 'standardise_text':
        if (needColumn) return needColumn;
        if (choice.trim === false && !choice.collapse_spaces && !value('case')) return 'Choose at least one change.';
        return { column, trim: choice.trim !== false, collapse_spaces: choice.collapse_spaces === true, ...(value('case') ? { case: value('case') } : {}) };
      case 'replace_values': {
        if (needColumn) return needColumn;
        const kept = pairs.filter((p) => p.from !== '');
        return kept.length ? { column, replacements: kept.map((p) => ({ from: p.from, to: p.to === '' ? null : p.to })) } : 'Enter a value to replace.';
      }
      case 'convert_type':
        if (needColumn) return needColumn;
        return { column, to: target, invalid: choice.invalid === 'missing' ? 'missing' : 'refuse',
          ...(target === 'datetime' && value('date_order') ? { date_order: value('date_order') } : {}) };
      case 'rename_column':
        if (needColumn) return needColumn;
        return value('to').trim() ? { column, to: value('to') } : 'Enter the new name.';
      case 'select_columns':
        return many.length ? { columns: many, mode: value('mode', 'remove') } : 'Choose at least one column.';
      case 'filter_rows': {
        const filters = toFilters(conditions, columns, strict);
        return filters.length ? { filters, action, mode: value('mode', 'all') } : 'Add a condition with a value.';
      }
      case 'derive_column': {
        const count = SINGLE.includes(calculation) ? 1 : PAIRED.includes(calculation) ? 2 : 0;
        const inputs = many.filter(Boolean);
        if (!value('name').trim()) return 'Name the new column.';
        if (count ? inputs.length !== count : inputs.length < 2) return count ? `Choose ${count} column(s).` : 'Choose at least two columns.';
        const extra: Params = calculation === 'scale' ? { factor: number('factor'), offset: number('offset') ?? 0 }
          : calculation === 'round' ? { decimals: number('decimals') ?? 0 }
            : calculation === 'bands' ? (value('bin_width') ? { bin_width: number('bin_width') } : { bins: number('bins') ?? 5 }) : {};
        if (calculation === 'scale' && !Number.isFinite(extra.factor)) return 'Enter the factor.';
        return { name: value('name'), operation: calculation, columns: inputs, ...extra };
      }
      default: {
        if (needColumn) return needColumn;
        const records = value('records').split(/[,\s]+/).filter(Boolean).map(Number);
        if (action === 'remove' && records.length) return { column, action, records };
        const lower = number('lower'), upper = number('upper');
        if (lower === undefined && upper === undefined) return 'Enter a lower or upper bound.';
        return { column, action, ...(lower !== undefined ? { lower } : {}), ...(upper !== undefined ? { upper } : {}) };
      }
    }
  };
  const built = build();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (typeof built !== 'string') onPreview({ operation, params: built });
  };

  const columnPicker = (label: string, options: ColumnInfo[], onPick?: (c: ColumnInfo | undefined) => void) =>
    <Select label={label} value={column} empty="Choose a column…" options={named(options)}
      onChange={(next) => { setColumn(next); setChoice((c) => ({ operation: c.operation, action: c.action })); setPairs([{ from: '', to: '' }]); onPick?.(columns.find((c) => c.name === next)); }} />;

  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <Select label="Operation" value={operation} onChange={choose} options={OPERATIONS} />

        {operation === 'fill_missing' && <>
          {columnPicker('Column with missing values', missing)}
          {info && <p className="basis-full text-xs text-ink-soft">{info.missing.toLocaleString()} of {session.overview.rows.toLocaleString()} values are missing. The preview states the value that would be filled in.</p>}
          <Select label="Fill with" value={method} onChange={(v) => set('method', v)} options={[
            ...(info && isNumber(info) ? [['median', 'Median'], ['mean', 'Mean']] as [string, string][] : []),
            ['mode', 'Most frequent value'], ['constant', 'A value I enter'], ['ffill', 'Previous value (ordered)'], ['bfill', 'Next value (ordered)']]} />
          {method === 'constant' && <Field label="Value"><input className="input w-full" maxLength={500} value={value('value')} onChange={(e) => set('value', e.target.value)} /></Field>}
          {(method === 'ffill' || method === 'bfill') && <Select label="Row order from" value={value('order_by')} empty="Choose a date or number…"
            onChange={(v) => set('order_by', v)} options={named(columns.filter((c) => (isNumber(c) || c.kind === 'datetime') && c.name !== column))} />}
        </>}

        {operation === 'drop_missing' && <>
          <Columns label="Remove rows missing a value in" columns={missing} chosen={many} onChange={setMany} />
          {many.length > 1 && <Select label="When" value={value('how', 'any')} onChange={(v) => set('how', v)} options={[['any', 'any of them is missing'], ['all', 'all of them are missing']]} />}
        </>}

        {operation === 'drop_duplicates' && <>
          <Select label="Keep" value={value('keep', 'first')} onChange={(v) => set('keep', v)}
            options={[['first', 'The first of each group'], ['last', 'The last of each group'], ['none', 'None: remove whole groups']]} />
          <Columns label="Compare these columns (none ticked: every column)" columns={columns} chosen={many} onChange={setMany} />
        </>}

        {operation === 'standardise_text' && <>
          {columnPicker('Text column', columns.filter(isText))}
          <label className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={choice.trim !== false} onChange={(e) => set('trim', e.target.checked)} /> Trim outer spaces</label>
          <label className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={choice.collapse_spaces === true} onChange={(e) => set('collapse_spaces', e.target.checked)} /> Collapse repeated spaces</label>
          <Select label="Letter case" value={value('case')} empty="Leave as is" onChange={(v) => set('case', v)} options={[['lower', 'lowercase'], ['upper', 'UPPERCASE'], ['title', 'Title Case']]} />
        </>}

        {operation === 'replace_values' && <>
          {columnPicker('Column', columns.filter((c) => isText(c) || isNumber(c)))}
          <div className="basis-full space-y-2">
            {pairs.map((pair, i) => <div key={i} className="flex flex-wrap items-center gap-2">
              <input aria-label={`Value ${i + 1} to replace`} className="input min-w-0 flex-1 basis-32" list="clean-values" placeholder="Current value (exact)"
                value={pair.from} onChange={(e) => setPairs(pairs.map((p, j) => (j === i ? { ...p, from: e.target.value } : p)))} />
              <span aria-hidden>→</span>
              <input aria-label={`Replacement ${i + 1}`} className="input min-w-0 flex-1 basis-32" placeholder="New value (empty: missing)"
                value={pair.to} onChange={(e) => setPairs(pairs.map((p, j) => (j === i ? { ...p, to: e.target.value } : p)))} />
              {pairs.length > 1 && <button type="button" className="link text-xs" onClick={() => setPairs(pairs.filter((_, j) => j !== i))}>Remove</button>}
            </div>)}
            <datalist id="clean-values">{(info?.top_values ?? []).map((t) => <option key={String(t.value)} value={String(t.value)} />)}</datalist>
            {pairs.length < 100 && <button type="button" className="link text-xs" onClick={() => setPairs([...pairs, { from: '', to: '' }])}>Add another replacement</button>}
          </div>
        </>}

        {operation === 'convert_type' && <>
          {columnPicker('Column', columns)}
          <Select label="Convert to" value={target} onChange={(v) => set('to', v)} options={[['number', 'Number'], ['text', 'Text'], ['boolean', 'True / false'], ['datetime', 'Date']]} />
          {target === 'datetime' && <Select label="Date order" value={value('date_order')} empty="Unambiguous (YYYY-MM-DD)" onChange={(v) => set('date_order', v)}
            options={[['dmy', 'Day-Month-Year'], ['mdy', 'Month-Day-Year'], ['ymd', 'Year-Month-Day']]} />}
          <label className="flex basis-full items-center gap-1.5 text-sm">
            <input type="checkbox" checked={choice.invalid === 'missing'} onChange={(e) => set('invalid', e.target.checked ? 'missing' : 'refuse')} />
            Leave values that cannot be converted missing (otherwise the change is refused)
          </label>
        </>}

        {operation === 'rename_column' && <>
          {columnPicker('Column', columns)}
          <Field label="New name"><input className="input w-full" maxLength={200} value={value('to')} onChange={(e) => set('to', e.target.value)} /></Field>
        </>}

        {operation === 'select_columns' && <>
          <Select label="Ticked columns are" value={value('mode', 'remove')} onChange={(v) => set('mode', v)}
            options={[['remove', 'removed'], ['keep', 'kept, in the order ticked']]} />
          <Columns label="Columns" columns={columns} chosen={many} onChange={setMany} />
        </>}

        {operation === 'filter_rows' && <>
          <Select label="Rows that match are" value={action} onChange={(v) => set('action', v)} options={[['remove', 'removed'], ['keep', 'kept (others removed)']]} />
          {conditions.length > 1 && <Select label="Match" value={value('mode', 'all')} onChange={(v) => set('mode', v)} options={[['all', 'every condition'], ['any', 'any condition']]} />}
          <div className="basis-full"><FilterEditor columns={columns} conditions={conditions} onChange={setConditions} strict={strict} onStrict={setStrict} idPrefix="clean" /></div>
          <p className="basis-full text-xs text-ink-soft">Unlike a global filter, this permanently changes the working data (until you undo it).</p>
        </>}

        {operation === 'derive_column' && <>
          <Field label="New column name"><input className="input w-full" maxLength={200} value={value('name')} onChange={(e) => set('name', e.target.value)} /></Field>
          <Select label="Calculation" value={calculation} onChange={(v) => { set('operation', v); setMany([]); }} options={CALCULATIONS} />
          {SINGLE.includes(calculation) || PAIRED.includes(calculation)
            ? Array.from({ length: SINGLE.includes(calculation) ? 1 : 2 }, (_, i) => <Select key={i} label={PAIRED.includes(calculation) ? (i ? 'Second column' : 'First column') : 'Column'}
              value={many[i] ?? ''} empty="Choose a number…" options={named(numeric)}
              onChange={(v) => { const next = [...many]; next[i] = v; setMany(next); }} />)
            : <Columns label="Numeric columns" columns={numeric} chosen={many} onChange={setMany} />}
          {calculation === 'scale' && <>
            <Field label="Factor"><input className="input w-full" inputMode="decimal" value={value('factor')} onChange={(e) => set('factor', e.target.value)} /></Field>
            <Field label="Offset (optional)"><input className="input w-full" inputMode="decimal" value={value('offset')} onChange={(e) => set('offset', e.target.value)} /></Field>
          </>}
          {calculation === 'round' && <Field label="Decimal places"><input className="input w-full" type="number" min={0} max={10} value={value('decimals', '0')} onChange={(e) => set('decimals', e.target.value)} /></Field>}
          {calculation === 'bands' && <>
            <Field label="Band width"><input className="input w-full" inputMode="decimal" placeholder="or number of bands" value={value('bin_width')} onChange={(e) => set('bin_width', e.target.value)} /></Field>
            <Field label="Number of bands"><input className="input w-full" type="number" min={1} max={100} disabled={!!value('bin_width')} value={value('bins', '5')} onChange={(e) => set('bins', e.target.value)} /></Field>
          </>}
        </>}

        {operation === 'handle_outliers' && <>
          {columnPicker('Numeric column', numeric, (c) => {
            const s = c?.stats;
            if (!s || s.q1 === null || s.q3 === null) return;
            const spread = Number(s.q3) - Number(s.q1);
            setChoice((now) => ({ ...now, lower: Number((Number(s.q1) - 1.5 * spread).toPrecision(6)), upper: Number((Number(s.q3) + 1.5 * spread).toPrecision(6)) }));
          })}
          <Select label="Action" value={action} onChange={(v) => set('action', v)} options={[['cap', 'Cap at the bounds'], ['remove', 'Remove rows outside']]} />
          <Field label="Lower bound"><input className="input w-full" inputMode="decimal" value={value('lower')} onChange={(e) => set('lower', e.target.value)} /></Field>
          <Field label="Upper bound"><input className="input w-full" inputMode="decimal" value={value('upper')} onChange={(e) => set('upper', e.target.value)} /></Field>
          {action === 'remove' && <Field label="Or only these record numbers" wide><input className="input w-full" placeholder="e.g. 14, 52" value={value('records')} onChange={(e) => set('records', e.target.value)} /></Field>}
          {info?.stats && <p className="basis-full text-xs text-ink-soft">Recorded range {String(info.stats.min)} to {String(info.stats.max)}. The suggested bounds are Tukey fences (1.5 × the middle half); they are not limits of what is valid.</p>}
        </>}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" className="btn-primary" disabled={typeof built === 'string'}>Preview change</button>
        {typeof built === 'string' && <p className="text-xs text-ink-soft">{built}</p>}
      </div>
    </form>
  );
}

import { useEffect, useState } from 'react';
import { BarChart3, LineChart, ScatterChart, Grid3x3, BoxSelect, Columns3, PieChart, Donut, Spline, TrendingUp, SquareDashed, Trash2 } from 'lucide-react';
import { api, ApiError, ChartResult, ColumnInfo, Filter, ResultsChange, SessionPayload } from './api';
import { Condition, FilterEditor, FilterError, fromFilters, toFilters } from './Filters';
import { Outdated, ResultView } from './ResultView';
import { Spinner } from '../components/ui';

type ChartType = 'bar' | 'pie' | 'donut' | 'histogram' | 'line' | 'scatter' | 'box' | 'violin' | 'ecdf' | 'heatmap' | 'missing';
type Kind = ColumnInfo['kind'];
type Banding = 'none' | 'width' | 'bins' | 'edges';

const TYPES: { id: ChartType; label: string; icon: typeof BarChart3; help: string }[] = [
  { id: 'bar', label: 'Bar', icon: BarChart3, help: 'Counts or an aggregate per category or value band.' },
  { id: 'histogram', label: 'Histogram', icon: Columns3, help: 'Distribution of one numeric column.' },
  { id: 'pie', label: 'Pie', icon: PieChart, help: 'Shares of a whole: counts or a sum.' },
  { id: 'donut', label: 'Donut', icon: Donut, help: 'A pie chart with an open centre.' },
  { id: 'line', label: 'Line', icon: LineChart, help: 'A count or aggregate over dates or an ordered number.' },
  { id: 'scatter', label: 'Scatter', icon: ScatterChart, help: 'Two numeric columns, with an optional trend line.' },
  { id: 'box', label: 'Box plot', icon: BoxSelect, help: 'Quartiles of a numeric column, optionally by group.' },
  { id: 'violin', label: 'Violin', icon: Spline, help: 'Shape of a numeric column, optionally by group.' },
  { id: 'ecdf', label: 'Cumulative', icon: TrendingUp, help: 'Share of values at or below each point.' },
  { id: 'heatmap', label: 'Correlation', icon: Grid3x3, help: 'Correlation matrix of 2–15 numeric columns.' },
  { id: 'missing', label: 'Missing', icon: SquareDashed, help: 'Share of empty values in each column.' },
];

interface Slot { kinds: Kind[]; required: boolean; maxUnique?: number; label: string }
interface Rule {
  x?: Slot; y?: Slot; color?: boolean;
  aggs?: string[];          // offered aggregations
  bands?: boolean;          // a numeric X can be cut into value bands
  top?: boolean; sort?: boolean; barmode?: boolean; trendline?: boolean; columns?: boolean;
}

const ALL_AGGS = ['count_rows', 'count_valid', 'count_missing', 'count_distinct', 'sum', 'mean', 'median', 'min', 'max', 'std'];
const SHARES = ['count_rows', 'count_valid', 'count_missing', 'sum'];
const CATEGORY: Slot = { kinds: ['categorical', 'boolean', 'numeric'], required: true, label: 'Category (X)' };
const VALUE: Slot = { kinds: ['numeric'], required: false, label: 'Value (Y, optional)' };
const MEASURE: Slot = { kinds: ['numeric'], required: true, label: 'Numeric column' };
const GROUP: Slot = { kinds: ['categorical', 'boolean', 'numeric'], required: false, label: 'Group by (optional)' };

const RULES: Record<ChartType, Rule> = {
  bar: { x: CATEGORY, y: VALUE, color: true, aggs: ALL_AGGS, bands: true, top: true, sort: true, barmode: true },
  pie: { x: CATEGORY, y: VALUE, aggs: SHARES, bands: true, top: true },
  donut: { x: CATEGORY, y: VALUE, aggs: SHARES, bands: true, top: true },
  histogram: { x: { ...MEASURE }, color: true, bands: true },
  line: { x: { kinds: ['datetime', 'numeric'], required: true, label: 'Date or number (X)' }, y: VALUE, color: true, aggs: ALL_AGGS },
  scatter: { x: { ...MEASURE, label: 'X' }, y: { ...MEASURE, label: 'Y' }, color: true, trendline: true },
  box: { y: MEASURE, x: GROUP, bands: true },
  violin: { y: MEASURE, x: GROUP, bands: true },
  ecdf: { x: MEASURE, color: true },
  heatmap: { columns: true },
  missing: {},
};

const COLOURS = ['blue', 'teal', 'green', 'orange', 'red', 'purple', 'pink', 'brown', 'yellow', 'navy', 'grey', 'black'];

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="flex min-w-0 flex-col gap-1 text-sm"><span className="font-semibold text-ink">{label}</span>{children}</label>;
}

function ColumnSelect({ slot, value, onChange, cols }: { slot: Slot; value: string; onChange: (v: string) => void; cols: ColumnInfo[] }) {
  return (
    <div className="min-w-[12rem] flex-1">
      <Field label={slot.label}>
        <select className="input w-full" value={value} onChange={(e) => onChange(e.target.value)}>
          {!slot.required && <option value="">— none —</option>}
          {slot.required && !value && <option value="">Choose a column…</option>}
          {cols.filter((c) => slot.kinds.includes(c.kind)).map((c) => <option key={c.name} value={c.name}>{c.name} · {c.kind}</option>)}
        </select>
      </Field>
    </div>
  );
}

/** What each chart type starts with, chosen from the columns this file has. */
function defaults(type: ChartType, cols: ColumnInfo[]) {
  const numeric = cols.filter((c) => c.kind === 'numeric').map((c) => c.name);
  const category = cols.find((c) => (c.kind === 'categorical' || c.kind === 'boolean') && c.unique <= 30)?.name ?? numeric[0] ?? '';
  const date = cols.find((c) => c.kind === 'datetime')?.name;
  const x = { bar: category, pie: category, donut: category, histogram: numeric[0], ecdf: numeric[0], line: date ?? numeric[0], scatter: numeric[0], box: '', violin: '', heatmap: '', missing: '' }[type] ?? '';
  const y = type === 'scatter' ? numeric[1] ?? '' : type === 'box' || type === 'violin' ? numeric[0] ?? '' : '';
  return { x, y, columns: type === 'heatmap' ? numeric.slice(0, 8) : [] };
}

export function ChartBuilder({ session, onResultsChange }: { session: SessionPayload; onResultsChange: ResultsChange }) {
  const cols = session.overview.column_info;
  const [type, setType] = useState<ChartType>('bar');
  const [x, setX] = useState(() => defaults('bar', cols).x);
  const [y, setY] = useState('');
  const [color, setColor] = useState('');
  const [agg, setAgg] = useState('count_rows');
  const [banding, setBanding] = useState<Banding>('none');
  const [bandText, setBandText] = useState('');
  const [closed, setClosed] = useState('left');
  const [barmode, setBarmode] = useState('group');
  const [trendline, setTrendline] = useState(false);
  const [sort, setSort] = useState('');
  const [colour, setColour] = useState('');
  const [titles, setTitles] = useState({ title: '', x_label: '', y_label: '' });
  const [topN, setTopN] = useState('');
  const [interval, setIntervalV] = useState('auto');
  const [method, setMethod] = useState('pearson');
  const [columns, setColumns] = useState<string[]>([]);
  const [conditions, setConditions] = useState<Condition[]>([]);
  const [strict, setStrict] = useState(false);
  const [includeStructural, setIncludeStructural] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const rule = RULES[type];
  const charts = session.results.filter((r): r is ChartResult => r.kind === 'chart');
  const info = (name: string) => cols.find((c) => c.name === name);
  const numericCols = cols.filter((c) => c.kind === 'numeric');
  const colorCols = cols.filter((c) => (c.kind === 'categorical' || c.kind === 'boolean') && c.unique <= 8);
  const banded = !!rule.bands && info(x)?.kind === 'numeric';
  const bandMode: Banding = type === 'histogram' && banding === 'none' ? 'bins' : banding;

  const choose = (next: ChartType) => {
    const start = defaults(next, cols);
    setType(next);
    setX(start.x);
    setY(start.y);
    setColumns(start.columns);
    setColor('');
    setAgg('count_rows');
    setBanding('none');
    setBandText('');
    setSort('');
    setTopN('');
    setError(null);
  };
  // A value column makes sense with a statistic of it; without one only rows can be counted.
  useEffect(() => { setAgg(y ? (type === 'pie' || type === 'donut' ? 'sum' : 'mean') : 'count_rows'); }, [y, type]);

  const edges = bandText.split(/[,\s]+/).filter(Boolean).map(Number);
  const problems: string[] = [];
  if (rule.x?.required && !x) problems.push(`Choose ${rule.x.label.toLowerCase()}.`);
  if (rule.y?.required && !y) problems.push(`Choose ${rule.y.label.toLowerCase()}.`);
  if (x && x === y) problems.push('X and Y should be different columns.');
  if (type === 'heatmap' && (columns.length < 2 || columns.length > 15)) problems.push('Select between 2 and 15 numeric columns.');
  if (banded && bandMode === 'width' && !(Number(bandText) > 0)) problems.push('Enter a band width above zero.');
  if (banded && bandMode === 'edges' && (edges.length < 2 || edges.some(Number.isNaN))) problems.push('Enter at least two band edges, such as 0, 40, 60, 100.');
  if (banded && bandMode === 'none' && type !== 'box' && type !== 'violin' && (info(x)?.unique ?? 0) > 30) problems.push(`${x} has many distinct values: group it into bands.`);

  const spec = (): Record<string, unknown> => {
    const result: Record<string, unknown> = { chart_type: type, include_structural: includeStructural };
    const filters = toFilters(conditions, cols, strict);
    if (filters.length) result.filters = filters;
    for (const [key, text] of Object.entries(titles)) if (text.trim()) result[key] = text.trim();
    if (colour && !color) result.colour = colour;
    if (type === 'heatmap') return { ...result, columns, method };
    if (rule.x && x) result.x = x;
    if (rule.y && y) result.y = y;
    if (rule.color && color) result.color = color;
    if (rule.aggs) result.agg = agg;
    if (banded && bandMode !== 'none') {
      if (bandMode === 'edges') result.bin_edges = edges;
      else if (bandMode === 'width') result.bin_width = Number(bandText);
      else result.bins = Number(bandText) || (type === 'histogram' ? 30 : 10);
      result.closed = closed;
    }
    if (rule.top && topN) result.top_n = Number(topN);
    if (rule.sort && sort) result.sort = sort;
    if (rule.barmode) result.barmode = barmode;
    if (rule.trendline) result.trendline = trendline;
    if (type === 'line' && info(x)?.kind === 'datetime') result.interval = interval;
    return result;
  };

  const create = async (filters?: Filter[]) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.chart(session.session_id, filters ? { ...spec(), filters } : spec());
      onResultsChange((current) => {
        const retained = new Set(res.retained_result_ids ?? current.map((r) => r.id));
        return [...current.filter((r) => retained.has(r.id) && r.id !== res.id), res];
      });
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    try {
      await api.deleteResult(session.session_id, id);
    } catch (err) {
      setError(err as ApiError);
      return;
    }
    onResultsChange((current) => current.filter((r) => r.id !== id));
  };

  const columnPicker = (
    <fieldset className="w-full">
      <legend className="text-sm font-semibold text-ink">Numeric columns ({columns.length} selected)</legend>
      {numericCols.length < 2 ? (
        <p className="mt-1 text-sm text-signal-dark">This dataset has fewer than two numeric columns, so a correlation matrix is not possible.</p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          {numericCols.map((c) => (
            <label key={c.name} className="flex cursor-pointer items-center gap-1.5 rounded-full border border-ink/15 bg-white px-3 py-1 text-sm font-medium hover:border-accent">
              <input type="checkbox" checked={columns.includes(c.name)}
                onChange={(e) => setColumns((s) => (e.target.checked ? [...s, c.name] : s.filter((n) => n !== c.name)))} />
              {c.name}
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );

  return (
    <div className="space-y-6">
      <section className="plate p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-paper-line pb-3">
          <h3 className="font-serif text-xl font-semibold text-ink">Chart type</h3>
          <span className="font-mono text-xs text-ink-faint">Aggregated on the server</span>
        </div>
        <div role="radiogroup" aria-label="Chart type" className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {TYPES.map((t) => {
            const active = type === t.id;
            return (
              <button
                key={t.id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => choose(t.id)}
                className={`rounded-xl border p-3.5 text-left text-sm transition-all ${
                  active
                    ? 'border-obsidian bg-obsidian text-white shadow-elevated'
                    : 'border-ink/15 bg-white text-ink hover:border-ink/50 hover:bg-paper'
                }`}
              >
                <t.icon aria-hidden className={`h-5 w-5 ${active ? 'text-signal' : 'text-accent'}`} />
                <span className="mt-2 block font-semibold">{t.label}</span>
                <span className={`mt-0.5 block text-xs leading-snug ${active ? 'text-white/75' : 'text-ink-soft'}`}>{t.help}</span>
              </button>
            );
          })}
        </div>

        <div className="mt-5 flex flex-wrap items-end gap-3.5 rounded-xl border border-paper-line bg-paper p-4">
          {type === 'heatmap' && columnPicker}
          {type === 'heatmap' && (
            <Field label="Method">
              <select className="input" value={method} onChange={(e) => setMethod(e.target.value)}>
                <option value="pearson">Pearson (linear)</option>
                <option value="spearman">Spearman (rank)</option>
              </select>
            </Field>
          )}
          {type === 'missing' && <p className="text-sm text-ink-soft">Shows every column, largest share of missing values first.</p>}
          {(type === 'box' || type === 'violin') && rule.y && <ColumnSelect slot={rule.y} value={y} onChange={setY} cols={cols} />}
          {rule.x && <ColumnSelect slot={rule.x} value={x} onChange={(v) => { setX(v); setBanding('none'); setBandText(''); }} cols={cols} />}
          {type !== 'box' && type !== 'violin' && rule.y && <ColumnSelect slot={rule.y} value={y} onChange={setY} cols={cols} />}
          {rule.aggs && (
            <Field label="Aggregation">
              <select className="input" value={agg} onChange={(e) => setAgg(e.target.value)}>
                {rule.aggs.map((a) => <option key={a} value={a} disabled={a !== 'count_rows' && !y}>{a.replaceAll('_', ' ')}{a !== 'count_rows' && !y ? ' (needs Y)' : ''}</option>)}
              </select>
            </Field>
          )}
          {rule.color && (
            <Field label="Colour by (optional)">
              <select className="input" value={color} onChange={(e) => setColor(e.target.value)}>
                <option value="">— none —</option>
                {colorCols.map((c) => <option key={c.name} value={c.name}>{c.name} · {c.unique} groups</option>)}
              </select>
            </Field>
          )}
          {banded && (
            <>
              <Field label="Value bands">
                <select className="input" value={bandMode} onChange={(e) => { setBanding(e.target.value as Banding); setBandText(''); }}>
                  {type !== 'histogram' && <option value="none">Use distinct values</option>}
                  <option value="bins">Number of bands</option>
                  <option value="width">Width of each band</option>
                  <option value="edges">Chosen edges</option>
                </select>
              </Field>
              {bandMode !== 'none' && (
                <Field label={bandMode === 'bins' ? 'How many bands' : bandMode === 'width' ? 'Band width' : 'Band edges'}>
                  <input className={`input ${bandMode === 'edges' ? 'w-56' : 'w-28'}`} inputMode={bandMode === 'edges' ? 'text' : 'decimal'}
                    value={bandText} onChange={(e) => setBandText(e.target.value)}
                    placeholder={bandMode === 'bins' ? (type === 'histogram' ? '30' : '10') : bandMode === 'width' ? '10' : '0, 40, 60, 100'} />
                </Field>
              )}
              {bandMode !== 'none' && (
                <Field label="Each band includes">
                  <select className="input" value={closed} onChange={(e) => setClosed(e.target.value)}>
                    <option value="left">its lower edge</option>
                    <option value="right">its upper edge</option>
                  </select>
                </Field>
              )}
            </>
          )}
          {rule.barmode && (
            <Field label="Bars">
              <select className="input" value={barmode} onChange={(e) => setBarmode(e.target.value)}>
                <option value="group">Side by side</option>
                <option value="stack">Stacked</option>
                <option value="percent">Percentages</option>
              </select>
            </Field>
          )}
          {rule.sort && !banded && (
            <Field label="Order">
              <select className="input" value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="">Largest first</option>
                <option value="ascending">Smallest first</option>
                <option value="label">By label</option>
              </select>
            </Field>
          )}
          {rule.top && !banded && (
            <Field label={type === 'bar' ? 'Categories shown' : 'Slices shown'}>
              <input className="input w-24" type="number" min={type === 'bar' ? 1 : 2} max={type === 'bar' ? 100 : 20}
                placeholder={type === 'bar' ? '20' : '10'} value={topN} onChange={(e) => setTopN(e.target.value)} />
            </Field>
          )}
          {type === 'line' && info(x)?.kind === 'datetime' && (
            <Field label="Date interval">
              <select className="input" value={interval} onChange={(e) => setIntervalV(e.target.value)}>
                {['auto', 'day', 'week', 'month', 'quarter', 'year'].map((i) => <option key={i} value={i}>{i}</option>)}
              </select>
            </Field>
          )}
          {rule.trendline && (
            <label className="flex items-center gap-2 pb-2 text-sm font-semibold text-ink">
              <input type="checkbox" checked={trendline} onChange={(e) => setTrendline(e.target.checked)} /> Trend line
            </label>
          )}
        </div>

        <details className="mt-3 rounded-xl border border-paper-line bg-white px-4 py-3">
          <summary className="cursor-pointer text-sm font-semibold text-ink">Filters, titles and colour{conditions.length > 0 && ` (${conditions.length} filter${conditions.length === 1 ? '' : 's'})`}</summary>
          <div className="mt-3 space-y-3">
            <FilterEditor columns={cols} conditions={conditions} onChange={setConditions} strict={strict} onStrict={setStrict} idPrefix="chart" />
            <div className="flex flex-wrap gap-3">
              {([['title', 'Chart title'], ['x_label', 'X axis label'], ['y_label', 'Y axis label']] as const).map(([key, label]) => (
                <Field key={key} label={label}>
                  <input className="input" maxLength={120} value={titles[key]} onChange={(e) => setTitles({ ...titles, [key]: e.target.value })} />
                </Field>
              ))}
              {type !== 'pie' && type !== 'donut' && type !== 'heatmap' && !color && (
                <Field label="Colour">
                  <select className="input" value={colour} onChange={(e) => setColour(e.target.value)}>
                    <option value="">Default</option>
                    {COLOURS.map((c) => <option key={c}>{c}</option>)}
                  </select>
                </Field>
              )}
            </div>
          </div>
        </details>

        {problems.length > 0 && <p className="mt-3 text-sm font-medium text-signal-dark">{problems.join(' ')}</p>}
        {error && <div className="mt-3"><FilterError error={error} disabled={busy}
          onPick={(filters) => { setConditions(fromFilters(filters)); create(filters); }} /></div>}
        {Boolean((session.details.structure as { excluded_rows?: unknown[] } | undefined)?.excluded_rows?.length) && (
          <label className="mt-3 flex gap-2 text-sm">
            <input type="checkbox" checked={includeStructural} onChange={(e) => setIncludeStructural(e.target.checked)} />
            Include flagged structural rows
          </label>
        )}
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <button type="button" className="btn-primary" disabled={busy || problems.length > 0} onClick={() => create()}>
            {busy ? 'Computing…' : 'Create chart'}
          </button>
          <span className="text-xs text-ink-faint">The chart and its computed table are saved to this session.</span>
        </div>
      </section>

      {busy && <Spinner label="Computing chart on the server…" />}
      {charts.length === 0 ? (
        <div className="card p-8 text-center text-sm text-ink-soft">
          No charts yet. Choose a chart type and columns above.
        </div>
      ) : (
        <div className="space-y-5">
          {[...charts].reverse().map((c) => (
            <article key={c.id} className="plate overflow-hidden">
              <div className="flex items-center justify-between gap-3 border-b border-paper-line bg-paper px-5 py-3.5">
                <h3 className="min-w-0 break-words font-serif text-lg font-semibold text-ink">{c.title}</h3>
                <button type="button" className="btn-secondary py-1.5 text-xs text-ink-soft hover:border-signal hover:bg-signal hover:text-white" onClick={() => remove(c.id)} aria-label={`Remove chart ${c.title}`}>
                  <Trash2 aria-hidden className="h-4 w-4" />
                </button>
              </div>
              <div className="p-4 sm:p-6">
                <Outdated session={session} record={c} scope={c.scope} onResultsChange={onResultsChange} />
                <ResultView result={c} compact />
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

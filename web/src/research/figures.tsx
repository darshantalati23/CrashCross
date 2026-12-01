import { useEffect, useMemo, useRef, useState } from 'react';
import type { Data, Layout, LayoutAxis, PlotRelayoutEvent } from 'plotly.js';
import { FigureFrame } from '../components/FigureFrame';
import { Plot } from '../components/Plot';
import { ErrorNote, Spinner } from '../components/ui';
import { type Cell, type Row, useCsvs, useJson } from '../lib/data';

const blue = '#4c72b0', red = '#c44e52', orange = '#dd8452', grey = '#999999';
const colours = [blue, orange, '#55a868', red, '#8172b3', '#937860'];
type Axis = Partial<LayoutAxis>;
type Panel = { title: string; data: Data[]; layout: Partial<Layout>; height: number; wide: boolean };
type Grid = { lon_edges: number[]; lat_edges: number[] };
type Options = { kind?: 'bar' | 'line' | 'dot' | 'step'; horizontal?: boolean; colour?: string | string[]; name?: string; ci?: [string, string]; fields?: string[] };
const n = (row: Row, key: string) => Number(row[key]);
const values = (rows: Row[], key: string) => rows.map((r) => r[key] == null ? null : n(r, key));
const groups = (rows: Row[], key: string) => [...new Set(rows.map((r) => r[key]))];
const where = (rows: Row[], key: string, value: Cell) => rows.filter((r) => r[key] === value);
const order = (rows: Row[], key: string) => [...rows].sort((a, b) => n(a, key) - n(b, key));
const axis = (title: string, options: Axis = {}): Axis => ({ title: { text: title }, ...options });
function category(rows: Row[], key: string, reverse = false): Axis {
  const labels = groups(rows, key).map(String);
  return { type: 'category', categoryorder: 'array', categoryarray: reverse ? labels.reverse() : labels };
}
const pct: Axis = { ticksuffix: '%' };
const count: Axis = { tickformat: ',d' };
const ci: [string, string] = ['ci_lower_95_percent', 'ci_upper_95_percent'];
const oddsCI: [string, string] = ['ci_lower_95', 'ci_upper_95'];
const escape = (value: string) => value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const hoverNames: Record<string, string> = {
  crashes: 'Known outcomes', population_known_n: 'Population with known outcome', pairwise_n: 'Reports with both values',
  severe_percent: 'Serious/fatal share (%)', fdr_bh_q: 'BH-adjusted q', serious_or_fatal: 'Serious/fatal outcomes',
  positives: 'Serious/fatal outcomes', known_n: 'Known outcomes', known: 'Known outcomes', records: 'Reports',
  ci_lower_95_percent: '95% interval lower (%)', ci_upper_95_percent: '95% interval upper (%)',
};
function hover(rows: Row[], keys: string[]) {
  return rows.map((row) => [...new Set(keys)].filter((key) => row[key] !== undefined).map((key) =>
    '<b>' + escape(hoverNames[key] ?? key.replaceAll('_', ' ')) + ':</b> ' + escape(String(row[key] ?? 'Unavailable')),
  ).join('<br>'));
}
function series(rows: Row[], key: string, metric: string, opt: Options = {}): Data {
  const { kind = 'line', horizontal, colour = blue, name, fields = [] } = opt;
  const categories = rows.map((r) => r[key]);
  const amounts = values(rows, metric);
  const error = opt.ci ? {
    [horizontal ? 'error_x' : 'error_y']: {
      type: 'data', symmetric: false, width: 3, thickness: 1.25,
      array: rows.map((r) => n(r, opt.ci![1]) - n(r, metric)),
      arrayminus: rows.map((r) => n(r, metric) - n(r, opt.ci![0])),
    },
  } : {};
  const common = {
    x: horizontal ? amounts : categories, y: horizontal ? categories : amounts, ...error,
    name, showlegend: !!name, customdata: hover(rows, [key, metric, ...fields, ...(opt.ci ?? [])]),
    hovertemplate: '%{customdata}<extra></extra>',
  };
  if (kind === 'bar') return { ...common, type: 'bar', orientation: horizontal ? 'h' : 'v', marker: { color: colour } } as Data;
  return {
    ...common, type: 'scatter', mode: kind === 'dot' ? 'markers' : kind === 'step' ? 'lines' : 'lines+markers',
    marker: { color: colour, size: 6 }, line: { color: Array.isArray(colour) ? colour[0] : colour, shape: kind === 'step' ? 'hv' : 'linear' },
  } as Data;
}
function grouped(rows: Row[], group: string, key: string, metric: string, opt: Options = {}, selected = groups(rows, group)): Data[] {
  return selected.map((name, i) => series(where(rows, group, name), key, metric, { name: String(name), colour: colours[i % colours.length], ...opt }));
}
function band(rows: Row[], key: string, metric: string, bounds: [string, string], opt: Options = {}): Data[] {
  const base = { x: values(rows, key), type: 'scatter' as const, mode: 'lines' as const, showlegend: false, hoverinfo: 'skip' as const };
  return [
    { ...base, y: values(rows, bounds[0]), line: { width: 0 } },
    { ...base, y: values(rows, bounds[1]), line: { width: 0 }, fill: 'tonexty', fillcolor: (opt.colour ?? blue) + '33' },
    series(rows, key, metric, { ...opt, fields: [...(opt.fields ?? []), ...bounds] }),
  ];
}
function chart(title: string, data: Data[], x: Axis, y: Axis, extra: Partial<Layout> = {}, height = 355, wide = false): Panel {
  return { title, data, layout: { xaxis: x, yaxis: y, ...extra }, height, wide };
}
function horizontal(title: string, rows: Row[], key: string, metric: string, unit: string, opt: Options = {}, scale: Axis = {}): Panel {
  return chart(title, [series(rows, key, metric, { kind: 'bar', horizontal: true, ...opt })],
    axis(unit, { rangemode: 'tozero', ...scale }), category(rows, key, true), {}, Math.max(275, 130 + rows.length * 21), true);
}
function simple(title: string, rows: Row[], key: string, metric: string, x: Axis, y: Axis, opt: Options = {}): Panel {
  return chart(title, [series(rows, key, metric, opt)], x, y);
}
function line(x: number[], y: number[], name?: string, colour = '#333333', dash: 'dash' | 'dot' = 'dash'): Data {
  return { type: 'scatter', mode: 'lines', x, y, name, showlegend: !!name, hoverinfo: 'skip', line: { color: colour, dash, width: 1 } };
}
function vertical(x: number, color = '#333333'): Partial<Plotly.Shape> {
  return { type: 'line', xref: 'x', yref: 'paper', x0: x, x1: x, y0: 0, y1: 1, line: { color, dash: 'dash', width: 1 } };
}
const diverging = [[0, '#3b4cc0'], [0.5, '#dddcdc'], [1, '#b40426']];
const magma = [[0, '#fcfdbf'], [0.25, '#fc8961'], [0.5, '#b73779'], [0.75, '#51127c'], [1, '#000004']];
function heat(title: string, xs: Cell[], ys: Cell[], grid: Row[][], metric: string, range: [number, number], fields: string[], annotate = true) {
  const z = grid.map((r) => values(r, metric));
  return chart(title, [{
    type: 'heatmap', x: xs.map(String), y: ys.map(String), z, zmin: range[0], zmax: range[1], colorscale: annotate ? diverging : magma,
    text: annotate ? z.map((row) => row.map((v) => v?.toFixed(2) ?? '')) : undefined, texttemplate: annotate ? '%{text}' : undefined,
    customdata: grid.map((row) => hover(row, [metric, ...fields])), hoverongaps: false,
    hovertemplate: '%{x} · %{y}<br>%{customdata}<extra></extra>', colorbar: { thickness: 12 },
  } as Data], { type: 'category', tickangle: -45 }, { type: 'category', autorange: 'reversed' }, {}, 425, true);
}
function matrix(title: string, rows: Row[], x: string, y: string, value: string, range: [number, number], fields: string[], annotate = true) {
  const xs = groups(rows, x), ys = groups(rows, y);
  const cells = ys.map((yy) => xs.map((xx) => rows.find((r) => r[x] === xx && r[y] === yy) ?? {}));
  return heat(title, xs, ys, cells, value, range, fields, annotate);
}
function mapPanel(title: string, rows: Row[], metric: string, grid: Grid, logarithmic: boolean, colorscale: string | (number | string)[][], colourTitle: string) {
  const lon = grid.lon_edges, lat = grid.lat_edges;
  const cells = new Map(rows.map((r) => [String(r.ix) + ':' + String(r.iy), r]));
  const indexed = lat.slice(1).map((_, iy) => lon.slice(1).map((_, ix) => cells.get(String(ix) + ':' + String(iy)) ?? {}));
  const max = Math.max(...rows.map((r) => n(r, metric)));
  const ticks = [1, 10, 100, 1000, 10000].filter((tick) => tick <= max);
  return chart(title, [{
    type: 'heatmap', x: lon, y: lat,
    z: indexed.map((row) => row.map((r) => n(r, metric) > 0 ? (logarithmic ? Math.log10(n(r, metric)) : n(r, metric)) : null)),
    zmin: logarithmic ? 0 : 1, zmax: logarithmic ? Math.log10(max) : max, colorscale, hoverongaps: false,
    customdata: indexed.map((row) => hover(row, [metric, 'reports', 'known_outcomes', 'lon_min', 'lon_max', 'lat_min', 'lat_max'])),
    hovertemplate: '%{customdata}<extra>0.01° cell</extra>',
    colorbar: { thickness: 12, title: { text: colourTitle }, ...(logarithmic ? {
      tickmode: 'array', tickvals: ticks.map(Math.log10), ticktext: ticks.map(String),
    } : {}) },
  } as Data], axis('Longitude', { type: 'linear', range: [lon[0], lon[lon.length - 1]], tickformat: '.2f', constrain: 'domain' }),
  axis('Latitude', { type: 'linear', range: [lat[0], lat[lat.length - 1]], tickformat: '.2f', scaleanchor: 'x',
    scaleratio: 1 / Math.cos(40.45 * Math.PI / 180), constrain: 'domain' }), {}, 500);
}

const fig = (name: string) => 'figure_data/' + name + '.csv';
const tab = (name: string) => 'tables/' + name + '.csv';
const model = (name: string) => 'model_metrics/' + name + '.csv';
const forestAxis: Axis = { type: 'log', tickmode: 'array', tickvals: [0.25, 0.5, 1, 2, 5, 10], ticktext: ['0.25', '0.5', '1', '2', '5', '10'] };
const forestTitle = 'Adjusted odds ratio (log scale), HC0 95% CI';
type Definition = { id: string; paths: Record<string, string>; render: (rows: Record<string, Row[]>, grid?: Grid) => Panel[]; grid?: boolean };
const figures: Record<string, Definition> = {};
function define(id: string, paths: Record<string, string>, render: Definition['render'], grid = false) {
  figures[id] = { id, paths, render, grid };
}

define('fig_2_1_missingness_top20', { a: fig('fig_2_1_data') }, ({ a }) => [
  horizontal('Fields with the highest percentage of missing values', order(a, 'display_order').reverse(), 'field', 'missing_percent',
    'Missing records (%)', { fields: ['missing_count', 'records'] }, { ...pct, range: [0, 105] }),
]);
define('fig_2_2_availability_by_year', { a: fig('fig_2_2_data') }, ({ a }) => {
  const panel = matrix('Missing values by year (%) for selected fields', a, 'CRASH_YEAR', 'field', 'missing_percent', [0, 100], ['missing_records', 'year_records'], false);
  panel.layout.xaxis = { ...panel.layout.xaxis, title: { text: 'Crash year' } };
  panel.layout.yaxis = { ...panel.layout.yaxis, title: { text: 'Field' } };
  const annotations = [[2018, 'SPEED_LIMIT', '2018 speed-limit gap'], [2024, 'HOUR_OF_DAY', '2024 hour gap'],
    [2024, 'ILLUMINATION', '2024 illumination gap']] as const;
  panel.layout.annotations = annotations.map(([year, field, label]) => ({
    x: String(year), y: field, text: label + ': ' + n(where(where(a, 'CRASH_YEAR', year), 'field', field)[0], 'missing_percent').toFixed(1) + '%',
    showarrow: true, ax: -85, ay: field === 'HOUR_OF_DAY' ? -18 : 16, bgcolor: '#ffffff',
  }));
  return [panel];
});
define('fig_n01_co_missingness', { a: fig('fig_n01_data') }, ({ a }) => {
  const keys = groups(a, 'field');
  return [heat('Co-missingness correlation between selected source fields', keys, keys,
    a.map((r) => keys.map((key) => ({ correlation: r[String(key)] }))), 'correlation', [-1, 1], [])];
});
define('fig_n02_speed_limit_anomaly', { a: fig('fig_n02a_data'), b: fig('fig_n02b_data'), c: fig('fig_n02c_data'), d: fig('fig_n02d_data') },
  ({ a, b, c, d }) => {
    const statuses = ['valid 5–85 mph', 'raw blank', 'zero (invalid)', 'other invalid'];
    const agencies = order(c, 'blank_percent').reverse().map((r) => ({
      ...r, agency: (typeof r.POLICE_AGCY === 'number' ? String(r.POLICE_AGCY).padStart(5, '0') : r.POLICE_AGCY) + ' (n=' + r.reports + ')',
    }));
    return [
      chart('(a) Posted speed-limit status by year', grouped(a, 'SPEED_STATUS', 'CRASH_YEAR', 'percent_of_year',
        { kind: 'bar', fields: ['records', 'year_records'] }, statuses), axis('Crash year', { tickformat: 'd' }), axis('% of reports', pct), { barmode: 'stack' }),
      chart('(b) 2018: blank speed limit by month', band(b, 'CRASH_MONTH', 'blank_percent', ci, { fields: ['blank', 'reports'] }),
        axis('Month', { dtick: 1 }), axis('% blank', pct)),
      horizontal('(c) 2018: blank share by police agency (Wilson 95% CI)', agencies, 'agency', 'blank_percent', '% blank',
        { kind: 'dot', ci, fields: ['blank', 'reports', 'groups_pooled'] }, pct),
      chart('(d) Blank speed limit by state-route key, 2016–2024 (year-groups with ≥100 reports)',
        grouped(d.filter((r) => n(r, 'reports') >= 100), 'KEY', 'YEAR', 'blank_percent', { fields: ['blank', 'reports'] }),
        axis('Crash year', { tickformat: 'd' }), axis('% blank', pct)),
    ];
  });
define('fig_3_1_modern_severity', { a: fig('fig_3_1a_data'), b: fig('fig_3_1b_data') }, ({ a, b }) => [
  horizontal('(a) Modern severity, 2016–2024 (n=103,890)', a, 'label', 'crash_records', 'Number of reported crashes',
    { colour: a.map((r) => r.binary_outcome === 'other known' ? blue : r.binary_outcome === 'unknown' ? grey : red),
      fields: ['severity_code', 'percent_of_reports', 'binary_outcome'] }, count),
  simple('(b) 2004–2015 raw codes (pre-standard definitions)', b, 'archival_code', 'crash_records',
    axis('Archival MAX_SEVERITY_LEVEL code', category(b, 'archival_code')), axis('Reported crashes', count),
    { kind: 'bar', colour: grey, fields: ['percent_of_reports'] }),
]);
define('fig_3_2_time_counts', {
  a: fig('fig_3_2a_data'), b: fig('fig_3_2b_data'), c: fig('fig_3_2c_data'), d: fig('fig_3_2d_data'),
}, ({ a, b, c, d }) => [
  simple('Crash records by year', a, 'CRASH_YEAR', 'records', axis('Year', { tickformat: 'd' }), axis('Records', count)),
  simple('Crash records by month', b, 'CRASH_MONTH', 'records', axis('Month', { dtick: 1 }), axis('Records', count), { kind: 'bar' }),
  simple('Crash records by day-of-week code', c, 'DAY_OF_WEEK_CODE', 'records', axis('Recorded day code', category(c, 'DAY_OF_WEEK_CODE')), axis('Records', count), { kind: 'bar' }),
  simple('Crash records by hour (valid hours n=235,041)', d, 'HOUR', 'records', axis('Hour of day', { dtick: 3 }), axis('Records', count),
    { kind: 'bar', fields: ['valid_hour_denominator'] }),
]);
define('fig_3_3_severity_trend', { a: tab('tab_b_1_annual_severity') }, ({ a }) => [
  chart('(a) Archival series: fatal-coded reports as % of all reports',
    band(a, 'CRASH_YEAR', 'fatal_percent_of_all_reports', ['fatal_ci_lower_95_percent', 'fatal_ci_upper_95_percent'],
      { fields: ['crash_records', 'fatal_code_records'] }), axis('Crash year', { tickformat: 'd' }), axis('Percent', pct),
    { shapes: [vertical(2015.5, red)], annotations: [{ x: 2015.5, y: 1, yref: 'paper', text: 'Severity standard changed (2016)', showarrow: false }] }),
  chart('(b) Serious/fatal share of known outcomes, 2016–2024',
    band(a.filter((r) => r.modern_known_records !== null), 'CRASH_YEAR', 'modern_serious_fatal_percent_of_known',
      ['modern_ci_lower_95_percent', 'modern_ci_upper_95_percent'], { colour: orange, fields: ['modern_known_records', 'modern_serious_fatal_records'] }),
    axis('Crash year', { tickformat: 'd' }), axis('Percent', pct)),
]);
define('fig_n03_two_am_investigation', {
  a: fig('fig_n03a_data'), b: fig('fig_n03b_data'), c: fig('fig_n03c_data'), d: fig('fig_n03d_data'),
}, ({ a, b, c, d }) => {
  const all = where(a, 'subset', 'all years');
  const dayGroups = ['day codes 1 and 7 (weekend)', 'day codes 2–6 (weekday)'].map((name, i) => {
    const days = b.filter((r) => [1, 7].includes(n(r, 'DAY_OF_WEEK')) === (i === 0));
    const rows = groups(days, 'HOUR').map((hour) => ({ hour, reports: where(days, 'HOUR', hour).reduce((sum, r) => sum + n(r, 'reports'), 0) }));
    return series(rows, 'hour', 'reports', { name, colour: colours[i] });
  });
  return [
    chart('(a) Reports by hour (bars) and alcohol-flag share (line)', [
      series(all, 'HOUR', 'reports', { kind: 'bar', colour: all.map((r) => r.HOUR === 2 ? red : blue), fields: ['percent_of_valid_hour_reports'] }),
      { ...series(all, 'HOUR', 'alcohol_flag_percent', { colour: '#111111', fields: ['alcohol_flag_set', 'alcohol_flag_nonmissing'] }), yaxis: 'y2' } as Data,
    ], axis('Hour', { dtick: 3 }), axis('Reports', count), {
      margin: { r: 65 }, yaxis2: axis('Recorded alcohol flag (% of non-missing)', { overlaying: 'y', side: 'right', ...pct, showgrid: false }),
    }, 355, true),
    chart('(b) Early-morning reports: weekend vs weekday day codes', dayGroups, axis('Hour', { dtick: 1 }), axis('Reports', count)),
    chart('(c) Recorded minute within hours 01–03 (valid HHMM)', [1, 2, 3].map((i) => ({
      ...series(c, 'MINUTE', 'hour_0' + i + '_reports', { name: '0' + i + ':mm', colour: colours[i - 1] }), mode: 'lines',
    } as Data)), axis('Minute'), axis('Reports', count)),
    chart('(d) 02:00 bin relative to mean of 01:00 and 03:00 bins', [
      series(d, 'YEAR', 'ratio_02_to_mean_01_03', { fields: ['valid_hour_reports', 'hour_01_reports', 'hour_02_reports', 'hour_03_reports'] }),
      line([2004, 2024], [1, 1]),
    ], axis('Year', { tickformat: 'd' }), axis('Ratio'), {
      annotations: [{ x: 2024, y: n(d[d.length - 1], 'ratio_02_to_mean_01_03'), text: '2024: only 387 valid hours', showarrow: true, ax: -75, ay: 25 }],
    }),
  ];
});
define('fig_n04_environment_counts', { a: fig('fig_n04_data') }, ({ a }) => [
  ['ILLUMINATION_LABEL', 'Recorded lighting'], ['WEATHER_GROUP', 'Grouped weather (provisional)'],
  ['ROAD_SURFACE_GROUP', 'Grouped road surface (provisional)'],
].map(([field, title]) => horizontal(title, order(where(a, 'field', field).filter((r) => r.shown_in_chart === 'True'), 'rank'),
  'category', 'records', 'Crash records', { fields: ['percent_of_reports'] }, count)));
define('fig_3_4_collision_road_context', { a: fig('fig_3_4_data') }, ({ a }) => {
  const shown = a.filter((r) => r.shown_in_chart === 'True').map((r) => ({ ...r, category: String(r.category) }));
  return groups(shown, 'panel_title').map((name) => horizontal(String(name), order(where(shown, 'panel_title', name), 'rank'),
    'category', 'records', 'Crash records', {}, count));
});
define('fig_3_5_people_vehicles_injuries', { a: fig('fig_3_5_data') }, ({ a }) => groups(a, 'variable').map((name) => {
  const rows = order(where(a, 'variable', name), 'display_order').map((r) => ({ ...r, display_bin: String(r.display_bin) }));
  return simple(String(name), rows, 'display_bin', 'records', axis('Recorded count', category(rows, 'display_bin')), axis('Crash records', count),
    { kind: 'bar', fields: ['non_missing_records', 'bin_rule'] });
}));
define('fig_n05_crash_factor_flags', { a: fig('fig_n05a_data'), b: fig('fig_n05b_data') }, ({ a, b }) => [
  horizontal('(a) Severity by recorded flag, 2016–2023 (Wilson 95% CI)', [...a].reverse().map((r) => ({
    ...r, label: String(r.flag) + ': ' + r.status + ' (n=' + Number(r.known_n).toLocaleString('en-US') + ')',
  })), 'label', 'share_percent', 'Serious/fatal share of known outcomes (%)',
  { kind: 'dot', ci, fields: ['known_n', 'serious_fatal'] }, pct),
  chart('(b) How often each flag is recorded, by year', grouped(b, 'flag', 'CRASH_YEAR', 'percent_flag_set', { fields: ['nonmissing'] }),
    axis('Crash year', { tickformat: 'd' }), axis('% of reports with flag = 1', pct)),
]);
define('fig_n06_outlier_boxplots', { a: fig('fig_n06a_data'), b: fig('fig_n06b_data') }, ({ a, b }) => a.map((r) => {
  const name = String(r.variable);
  const rows = where(b, 'variable', name);
  return chart(name, [
    { type: 'box', name, q1: [r.q1], median: [r.median], q3: [r.q3], lowerfence: [r.whisker_low], upperfence: [r.whisker_high],
      boxpoints: false, showlegend: false, marker: { color: blue } } as Data,
    { type: 'scatter', mode: 'markers', x: rows.map(() => name), y: values(rows, 'flier_value'), showlegend: false,
      marker: { color: '#333333', size: 5, symbol: 'diamond-open' }, customdata: hover(rows, ['flier_value', 'records']),
      hovertemplate: '%{customdata}<extra></extra>' },
  ], { type: 'category', showticklabels: false }, axis('Recorded value', count));
}));
define('fig_3_6_correlations', { a: fig('fig_3_6_data') }, ({ a }) => ['pearson', 'spearman'].map((key) =>
  matrix((key === 'pearson' ? 'Pearson' : 'Spearman') + ' correlation', a, 'variable_x', 'variable_y', key, [-1, 1], ['pairwise_n'])));
define('fig_3_7_conditional_severity', { a: fig('fig_3_7_data') }, ({ a }) => groups(a, 'panel').map((name) => {
  const rows = order(where(a, 'panel', name), 'display_order').reverse();
  return horizontal(String(name), rows, 'category', 'severe_percent', 'Serious/fatal share of known outcomes (%)', {
    ci, colour: rows.map((r) => r.category === 'Hit pedestrian' ? red : blue), fields: ['crashes', 'serious_or_fatal', 'population_known_n'],
  }, { ...pct, range: [0, 1.35 * Math.max(...rows.map((r) => n(r, ci[1])))] });
}));
define('fig_n07_outcome_coverage', { a: tab('tab_outcome_coverage_by_collision') }, ({ a }) => {
  const rows = order(a.filter((r) => n(r, 'all_reports') >= 100), 'observed_share_percent').reverse();
  return [
    horizontal('(a) Outcome coverage: known ÷ all reports', rows, 'COLLISION_LABEL', 'coverage_percent', 'Known outcomes (%)',
      { colour: '#8172b3', fields: ['known', 'all_reports', 'unknown'] }, { ...pct, range: [0, 115] }),
    horizontal('(b) Serious/fatal share among known outcomes (Wilson 95% CI)', rows, 'COLLISION_LABEL', 'observed_share_percent',
      'Serious/fatal share (%)', { kind: 'dot', ci, fields: ['positives', 'known'] }, pct),
  ];
});
define('fig_n08_unknown_outcome_sensitivity', { a: fig('fig_n08_data'), b: tab('tab_outcome_coverage_by_collision') }, ({ a, b }) => {
  const data = ['Hit pedestrian', 'Angle'].flatMap((group, i) => {
    const rows = where(a, 'collision_group', group).map((r) => ({ ...r, assumption_percent: 100 * n(r, 'assumed_unknown_positive_share') }));
    const observed = n(where(b, 'COLLISION_LABEL', group)[0], 'observed_share_percent');
    return [
      { ...series(rows, 'assumption_percent', 'share_all_reports_percent', { name: group, colour: colours[i], fields: ['positives', 'unknown', 'all_reports'] }), mode: 'lines' } as Data,
      line([0, 100], [observed, observed], group + ': observed known-outcome share ' + observed.toFixed(2) + '%', colours[i], 'dot'),
    ];
  });
  return [chart('Sensitivity of the hit-pedestrian vs angle comparison to unknown outcomes', data,
    axis('Assumed serious/fatal share among unknown outcomes (%, same for both groups)', { ...pct, range: [0, 100] }),
    axis('Serious/fatal share among all reports (%)', pct), {}, 400, true)];
});
define('fig_3_8_adjusted_or_forest', { a: fig('fig_3_8_data') }, ({ a }) => {
  const prefixes: Record<string, string> = { COLLISION_LABEL: 'Collision', TIME_PERIOD: 'Time', ILLUMINATION_LABEL: 'Illumination', INTERSECTION_LABEL: 'Intersection' };
  const rows: Row[] = order(a, 'display_order').map((r) => ({ ...r, contrast: prefixes[String(r.variable)] + ': ' + String(r.label) }));
  return [chart('Adjusted associations with serious/fatal outcome, 2016–2023 (red = BH q ≥ 0.05)', [
    series(rows, 'contrast', 'odds_ratio', { kind: 'dot', horizontal: true, ci: oddsCI,
      colour: rows.map((r) => r.q_below_0_05 === 'True' ? blue : red), fields: ['fdr_bh_q', 'n', 'events'] }),
  ], axis(forestTitle, forestAxis), category(rows, 'contrast'), { shapes: [vertical(1)] }, 730, true)];
});
define('fig_n09_glm_sensitivity', { a: fig('fig_n09_data') }, ({ a }) => {
  const headline = ['Hit pedestrian', 'Head-on', 'Noncollision', 'Rear-end', 'Night', 'Morning', 'Dark: no streetlights'];
  const selected = a.filter((r) => headline.includes(String(r.level)));
  const offsets = [-0.26, -0.09, 0.09, 0.26];
  const data = groups(selected, 'specification').map((name, i) => {
    const rows: Row[] = where(selected, 'specification', name).map((r) => ({ ...r, y: headline.indexOf(String(r.level)) + offsets[i] }));
    return series(rows, 'y', 'odds_ratio', { name: String(name) + ' (n=' + Number(rows[0].n).toLocaleString('en-US') + ', events='
      + Number(rows[0].events).toLocaleString('en-US') + ')', kind: 'dot', horizontal: true, colour: colours[i], ci: oddsCI,
    fields: ['level', 'reference', 'n', 'events', 'fdr_bh_q'] });
  });
  const ticktext = headline.map((level) => level + ' vs ' + selected.find((r) => r.level === level)?.reference);
  return [chart('Headline adjusted contrasts under four specifications', data, axis(forestTitle, forestAxis),
    { tickmode: 'array', tickvals: headline.map((_, i) => i), ticktext, autorange: 'reversed' }, { shapes: [vertical(1)] }, 435, true)];
});
define('fig_4_1_historical_concentration', { a: 'spatial/fig_4_1_grid.csv' }, ({ a }, grid) => [
  mapPanel('Candidate-coordinate crash concentration, 2004–2024 (n=238,168)', a, 'reports', grid!, true, 'Viridis', 'Reported crashes per 0.01° cell (log scale)'),
], true);
define('fig_4_2_common_era_spatial_layers', { a: 'spatial/fig_4_2_grid.csv' }, ({ a }, grid) => [
  mapPanel('(a) All candidate records (n=93,184)', a, 'reports', grid!, true, 'Viridis', 'Reports per cell (log scale)'),
  mapPanel('(b) Serious/fatal events (3,213 / 77,081 known)', a, 'serious_fatal_events', grid!, false, magma, 'Serious/fatal events per cell'),
  mapPanel('(c) Recorded pedestrian or cyclist involvement (3,296 / 93,184)', a, 'ped_or_cyclist_reports', grid!, false, magma, 'Reports per cell'),
], true);

const workflowSelection = [
  'Constant training prevalence', 'Collision lookup (smoothed, m=20)', 'Logistic Regression context-only',
  'Logistic Regression + collision', 'Random Forest + collision', 'HistGradientBoosting + collision',
];
define('fig_5_1_ap_top5', { a: fig('fig_5_1_data'), b: model('tab_f_1_review_queues') }, ({ a, b }) => {
  const rows = order(a, 'display_order').reverse().map((r) => ({ ...where(where(b, 'budget_percent', 5), 'workflow', r.workflow)[0], ...r }));
  const colour = rows.map((r) => String(r.role).startsWith('baseline') ? grey : blue);
  const prevalence = n(rows[0], 'evaluation_prevalence');
  const ap = horizontal('(a) Average precision', rows, 'workflow', 'average_precision', 'Average precision (year-month block bootstrap 95% CI)',
    { colour, ci: ['ap_2_5_percentile', 'ap_97_5_percentile'], fields: ['evaluation_prevalence'] });
  const queue = horizontal('(b) Top-5% review queue', rows, 'workflow', 'top5_precision_percent',
    'Precision among top 5% of evaluation records (%)', { colour, fields: ['top5_recall_percent', 'records_flagged', 'serious_fatal_found'] }, { ...pct, range: [0, 30] });
  ap.layout.shapes = [vertical(prevalence, red)];
  queue.layout.shapes = [vertical(100 * prevalence, red)];
  return [ap, queue];
});
define('fig_n11_reliability', { a: model('fig_n11_reliability') }, ({ a }) => {
  const selected = ['Collision lookup (smoothed, m=20)', 'Logistic Regression + collision',
    'Calibrated Logistic Regression + collision', 'HistGradientBoosting + collision'];
  const traces = selected.map((name, i) => {
    const rows = where(a, 'workflow', name);
    return series(rows, 'mean_predicted_probability', 'observed_fraction', {
      name: name + ' (Brier ' + n(rows[0], 'brier_score').toFixed(4) + ')', colour: colours[i],
      fields: ['records', 'bin', 'brier_score'],
    });
  });
  return [chart('Reliability on 2022–2024 evaluation records', [...traces, line([0.001, 1], [0.001, 1], 'Ideal calibration')],
    axis('Mean predicted probability (bin)', { type: 'log' }), axis('Observed serious/fatal fraction (bin)', { type: 'log' }), {}, 440)];
});
define('fig_n10_pr_curves', { a: model('fig_n10_pr_curves'), b: fig('fig_5_1_data') }, ({ a, b }) => {
  const prevalence = n(b[0], 'evaluation_prevalence');
  return [chart('Precision–recall, later-period evaluation 2022–2024', [
    ...grouped(a, 'workflow', 'recall', 'precision', { kind: 'step' }, workflowSelection),
    line([0, 1], [prevalence, prevalence], 'Evaluation prevalence'),
  ], axis('Recall', { range: [0, 1] }), axis('Precision', { range: [0, 1] }), {}, 445)];
});
define('fig_n12_roc_curves', { a: model('fig_n12_roc_curves') }, ({ a }) => [
  chart('ROC curves, later-period evaluation 2022–2024', [
    ...grouped(a, 'workflow', 'false_positive_rate', 'true_positive_rate', {}, workflowSelection).map((trace) => ({ ...trace, mode: 'lines' } as Data)),
    line([0, 1], [0, 1], 'Chance'),
  ], axis('False positive rate', { range: [0, 1] }), axis('True positive rate', { range: [0, 1] }), {}, 445),
]);

// Default axis bounds measured from the saved report artwork. Plotly uses log10
// bounds on log axes. Categorical axes keep their explicit label ordering.
type Bounds = [number, number];
const publishedBounds: Record<string, [Bounds | null, Bounds | null][]> = {
  fig_2_1_missingness_top20: [[[0, 104.37627], null]],
  fig_3_1_modern_severity: [[[0, 59098.2], null], [null, [0, 75953.85]]],
  fig_3_2_time_counts: [[[2003, 2025], [9710.75, 13060.25]], [[0.01, 12.99], [0, 25353.3]],
    [null, [0, 43342.95]], [[-1.59, 24.59], [0, 18348.75]]],
  fig_3_3_severity_trend: [[[2003, 2025], [0.25646, 1.0204]], [[2015.6, 2024.4], [3.13350, 5.31008]]],
  fig_3_4_collision_road_context: [[[0, 70027.65], null], [[0, 177490.95], null], [[0, 148071], null], [[0, 221953.2], null]],
  fig_3_5_people_vehicles_injuries: [[null, [0, 96234.60]], [null, [0, 140455.35]], [null, [0, 145962.60]],
    [null, [0, 259779.45]], [null, [0, 255108]], [null, [0, 252732.90]]],
  fig_3_8_adjusted_or_forest: [[[-0.71136, 1.16802], null]],
  fig_5_1_ap_top5: [[[0, 0.19008], null], [[0, 30], null]],
  fig_n02_speed_limit_anomaly: [[[2002.56, 2025.44], [0, 100]], [[0.45, 12.55], [0, 105]],
    [[0, 100], null], [[2015.6, 2024.4], [-3.46816, 72.83143]]],
  fig_n03_two_am_investigation: [[[-1.59, 24.59], [0, 18348.75]], [[-0.3, 6.3], [918.20, 6039.8]],
    [[-2.95, 61.95], [8.4, 483.6]], [[2003, 2025], [0.75581, 1.72793]]],
  fig_n04_environment_counts: [[[0, 156363.9], null], [[0, 202470.45], null], [[0, 191641.80], null]],
  fig_n05_crash_factor_flags: [[[2.87425, 15.62225], null], [[2003, 2025], [0.81361, 16.40056]]],
  fig_n06_outlier_boxplots: [[null, [-4.95, 103.95]], [null, [-0.8, 16.8]], [null, [-2.2, 46.2]]],
  fig_n07_outcome_coverage: [[[0, 115], null], [[-0.90839, 30.35877], null]],
  fig_n08_unknown_outcome_sensitivity: [[[-5, 105], [0.33712, 53.89056]]],
  fig_n09_glm_sensitivity: [[[-0.60206, 1.1656], null]],
  fig_n10_pr_curves: [[[-0.05, 1.05], [-0.05, 1.05]]],
  fig_n11_reliability: [[[-1.94712, 0.09272], [-2.05322, 0.09777]]],
  fig_n12_roc_curves: [[[-0.05, 1.05], [-0.05, 1.05]]],
};
function reportPanels(figure: Definition, data: Record<string, Row[]>, grid?: Grid) {
  return figure.render(data, grid).map((panel, i) => {
    const [x, y] = publishedBounds[figure.id]?.[i] ?? [];
    if (x) panel.layout.xaxis = { ...panel.layout.xaxis, range: x };
    if (y) panel.layout.yaxis = { ...panel.layout.yaxis, range: y };
    return panel;
  });
}

function PlotPanel({ panel, onZoom }: { panel: Panel; onZoom: (event: PlotRelayoutEvent) => void }) {
  const element = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!element.current) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    }, { rootMargin: '450px' });
    observer.observe(element.current);
    return () => observer.disconnect();
  }, []);
  return (
    <section ref={element} className="min-w-0">
      <h3 className="px-2 text-sm font-semibold">{panel.title}</h3>
      <div className="overflow-x-auto">
        <div className={panel.wide ? 'min-w-[520px]' : 'min-w-0'}>
          {visible ? (
            <Plot data={panel.data} height={panel.height} ariaLabel={panel.title} onRelayout={onZoom}
              layout={{ ...panel.layout, uirevision: panel.title, legend: { itemclick: false, itemdoubleclick: false } }}
              config={{ displayModeBar: 'hover', doubleClick: false, modeBarButtonsToRemove: ['lasso2d', 'select2d', 'autoScale2d', 'resetScale2d'], toImageButtonOptions: { format: 'svg' } }} />
          ) : <div style={{ height: panel.height }} />}
        </div>
      </div>
    </section>
  );
}

function FigureWithData({ figure, label, caption, grid }: { figure: Definition; label: string; caption: string; grid?: ReturnType<typeof useJson<Grid>> }) {
  const { data, error, loading } = useCsvs(figure.paths);
  const [zoomed, setZoomed] = useState<string[]>([]);
  const [reset, setReset] = useState(0);
  const gridData = grid?.data;
  const panels = useMemo(() => data && (!figure.grid || gridData) ? reportPanels(figure, data, gridData ?? undefined) : [], [data, figure, gridData]);

  function trackZoom(title: string, event: PlotRelayoutEvent) {
    const changes = Object.keys(event);
    if (changes.some((key) => /^[xy]axis\d*\.range/.test(key))) setZoomed((old) => old.includes(title) ? old : [...old, title]);
    else if (changes.some((key) => /^[xy]axis\d*\.autorange$/.test(key))) setZoomed((old) => old.filter((name) => name !== title));
  }

  return (
    <FigureFrame label={label} caption={caption} exploring={zoomed.length > 0} onReset={() => { setZoomed([]); setReset((i) => i + 1); }}>
      {(error || grid?.error) && <ErrorNote>{error ?? grid?.error}</ErrorNote>}
      {(loading || grid?.loading) && <Spinner label="Loading saved figure data…" />}
      <div className="grid min-w-0 gap-6">
        {panels.map((panel) => <PlotPanel key={String(reset) + panel.title} panel={panel} onZoom={(event) => trackZoom(panel.title, event)} />)}
      </div>
    </FigureFrame>
  );
}

function GridFigure(props: { figure: Definition; label: string; caption: string }) {
  const grid = useJson<Grid>('spatial/grid_metadata.json');
  return <FigureWithData {...props} grid={grid} />;
}

export function ReportFigure({ asset, label, caption }: { asset: string; label: string; caption: string }) {
  const figure = figures[asset];
  if (!figure) return <FigureFrame label={label} caption={caption}><ErrorNote>Published chart data is unavailable.</ErrorNote></FigureFrame>;
  const Frame = figure.grid ? GridFigure : FigureWithData;
  return <Frame figure={figure} label={label} caption={caption} />;
}

import { Link } from 'react-router-dom';
import {
  BookOpen, FolderOpen, BarChart3, FlaskConical, ArrowRight,
  ShieldAlert, CheckCircle2, Ban, ArrowUpRight,
} from 'lucide-react';
import { Callout } from '../components/ui';
import { HeroArt } from '../components/HeroArt';
import report from '../content/report-v7.json';

const CHAPTERS = [
  { to: '/introduction', n: '01', pages: 'pp. 12–13', title: 'Introduction', text: 'Motivation, the four study questions, scope and how to read the results.' },
  { to: '/data-cleaning', n: '02', pages: 'pp. 14–19', title: 'Data Cleaning', text: 'Source checks, variable roles, duplicates, missingness by field and year, retained unknowns.' },
  { to: '/visualization', n: '03', pages: 'pp. 20–33', title: 'Visualization', text: 'Severity mix, time patterns and the 2016 boundary, context, counts, conditional shares, tests and odds ratios.' },
  { to: '/feature-engineering', n: '04', pages: 'pp. 34–38', title: 'Feature Engineering', text: 'Derived variables, leakage safeguards, the coordinate audit and historical spatial concentration.' },
  { to: '/model-fitting', n: '05', pages: 'pp. 39–44', title: 'Model Fitting', text: 'Chronological severity classification, model comparison, review queues, calibration and uncertainty.' },
  { to: '/conclusion', n: '06', pages: 'pp. 45–47', title: 'Conclusion & Future Scope', text: 'Findings, future work and the CrashCross research platform.' },
];

const COLLISION_SHARES = [
  { label: 'Hit pedestrian', pct: 26.87, note: '496 of 1,846 known · OR 10.633 vs Angle', tone: 'bg-signal' },
  { label: 'Head-on', pct: 9.48, note: 'Adjusted OR 2.744 vs Angle', tone: 'bg-warn' },
  { label: 'Angle', pct: 3.33, note: 'Adjusted model reference category (OR 1.00)', tone: 'bg-accent' },
  { label: 'Rear-end', pct: 1.74, note: 'Adjusted OR 0.453 vs Angle', tone: 'bg-ink/45' },
];

export function Overview() {
  const findingsHtml = report.chapters['6'].blocks.find((b) => b.kind === 'prose')?.html ?? '';
  return (
    <div>
      {/* DRAMATIC BROADSHEET HERO */}
      <section className="bg-survey-grid relative overflow-hidden border-b border-obsidian-border text-white">
        <HeroArt />
        <div className="relative z-10 mx-auto grid max-w-7xl gap-10 px-4 py-12 lg:grid-cols-12 lg:items-center lg:gap-12 lg:px-8 lg:py-16">
          <div className="lg:col-span-7">
            <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3.5 py-1 font-mono text-[0.7rem] font-semibold uppercase tracking-[0.16em] text-white/85">
              <span className="h-2 w-2 rounded-full bg-signal" aria-hidden />
              IT 462 Exploratory Data Analysis · Group B8 · Autumn 2026
            </div>

            <h1 className="mt-5 font-serif text-4xl font-semibold leading-[1.05] tracking-tight text-white sm:text-6xl">
              Road accidents in Allegheny County, Pennsylvania
            </h1>
            <p className="mt-3 font-serif text-xl italic text-white/75 sm:text-2xl">
              A study of police-reported crash records, 2004–2024
            </p>
            <p
              className="mt-6 max-w-2xl text-[1.03rem] leading-[1.75] text-white/80"
              dangerouslySetInnerHTML={{ __html: report.abstract }}
            />

            <div className="mt-8 flex flex-wrap gap-3">
              <Link to="/report" className="btn-primary text-[0.95rem]">
                <BookOpen aria-hidden className="h-4 w-4" /> Read the report
              </Link>
              <Link to="/introduction" className="btn-dark text-[0.95rem]">
                Start with Chapter 1 <ArrowRight aria-hidden className="h-4 w-4" />
              </Link>
              <Link to="/resources" className="btn-dark text-[0.95rem]">
                <FolderOpen aria-hidden className="h-4 w-4" /> Resources &amp; downloads
              </Link>
            </div>

            <p className="mt-8 border-t border-white/10 pt-4 text-xs leading-relaxed text-white/55">
              Vishesh Shah · Atharv Trivedi · Darshan Talati · Dharmesh Upadhyay — under the guidance of Dr. Gopinath Panda, Dhirubhai Ambani University.
            </p>
          </div>

          {/* CENTRAL VISUAL SPECIMEN FOR 248,810 RECORDS */}
          <div className="lg:col-span-5">
            <aside
              aria-label="Extract anatomy and denominators"
              className="rounded-2xl border border-obsidian-border bg-obsidian-surface/95 p-6 shadow-elevated backdrop-blur-sm"
            >
              <div className="flex items-center justify-between border-b border-obsidian-border pb-3">
                <span className="font-mono text-[0.68rem] font-semibold uppercase tracking-[0.16em] text-teal-300">
                  Extract anatomy · 2004–2024
                </span>
                <span className="rounded-full bg-white/10 px-2.5 py-0.5 font-mono text-[0.65rem] text-white/80">
                  v7-20261130T171533Z
                </span>
              </div>

              <div className="mt-5 flex items-baseline justify-between gap-4">
                <div>
                  <p className="font-stat text-6xl font-extrabold leading-none tracking-tight text-white tabular-nums sm:text-7xl">
                    248,810
                  </p>
                  <p className="mt-1.5 text-sm font-medium text-white/80">
                    police-reported crash records
                  </p>
                </div>
                <div className="text-right font-mono text-xs text-white/60">
                  <p className="text-white/90">191 fields</p>
                  <p>0 duplicate IDs</p>
                </div>
              </div>

              {/* Proportional composition bars from verified v7 cohort counts */}
              <div className="mt-6 space-y-4">
                <div>
                  <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-2 text-xs">
                    <span className="font-medium text-white/85">Modern-era known outcomes (2016–2024)</span>
                    <span className="font-mono font-semibold text-teal-300 tabular-nums">83.12% · 86,357</span>
                  </div>
                  <div className="flex h-3 w-full overflow-hidden rounded-full bg-white/10" role="img" aria-label="86,357 known outcomes (83.12%) versus 17,533 unknown (16.88%) out of 103,890 modern-era reports">
                    <div className="bg-teal-400" style={{ width: '83.12%' }} />
                    <div className="bg-slate-600" style={{ width: '16.88%' }} />
                  </div>
                  <p className="mt-1 font-mono text-[0.68rem] text-white/50">
                    17,533 unknown outcomes retained separately out of 103,890 modern reports
                  </p>
                </div>

                <div>
                  <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-2 text-xs">
                    <span className="font-medium text-white/85">Common-era window (2016–2023)</span>
                    <span className="font-mono font-semibold text-signal tabular-nums">77,476 · 4.17% serious/fatal</span>
                  </div>
                  <div className="flex h-3 w-full overflow-hidden rounded-full bg-white/10" role="img" aria-label="3,233 serious/fatal (4.17%) out of 77,476 common-era known-severity records">
                    <div className="bg-signal" style={{ width: '4.17%' }} />
                    <div className="bg-white/25" style={{ width: '95.83%' }} />
                  </div>
                  <p className="mt-1 font-mono text-[0.68rem] text-white/50">
                    3,233 serious/fatal outcomes · excludes pre-2016 standard &amp; 2024 gaps
                  </p>
                </div>

                <div>
                  <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-2 text-xs">
                    <span className="font-medium text-white/85">Chronological evaluation (2022–2024)</span>
                    <span className="font-mono font-semibold text-amber-300 tabular-nums">27,697 · 4.44% prevalence</span>
                  </div>
                  <div className="flex h-3 w-full overflow-hidden rounded-full bg-white/10" role="img" aria-label="1,231 serious/fatal (4.44%) out of 27,697 chronological test records">
                    <div className="bg-amber-400" style={{ width: '4.44%' }} />
                    <div className="bg-white/25" style={{ width: '95.56%' }} />
                  </div>
                  <p className="mt-1 font-mono text-[0.68rem] text-white/50">
                    Best retrospective AP 0.1548 (HistGradientBoosting + collision; lookup AP 0.1136)
                  </p>
                </div>
              </div>

              <div className="mt-5 rounded-lg border border-signal/35 bg-signal/10 px-3.5 py-2.5 text-xs leading-relaxed text-white/85">
                <strong className="font-semibold text-white">Denominator rule:</strong> No vehicle-miles-travelled data exists here; every percentage is a share of <em>reported</em> crashes, not crash risk.
              </div>
            </aside>
          </div>
        </div>
      </section>

      {/* SOURCE & BOUNDARY TICKER */}
      <div className="border-b border-ink/15 bg-obsidian-surface text-white/80">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 text-xs lg:px-8">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span><strong className="text-white">Source:</strong> WPRDC Allegheny County Crash Data (CC0)</span>
            <span aria-hidden className="hidden text-white/30 sm:inline">|</span>
            <span><strong className="text-white">2016 Break:</strong> Injury severity standard changed</span>
            <span aria-hidden className="hidden text-white/30 sm:inline">|</span>
            <span><strong className="text-white">2024 Gap:</strong> 387 of 10,228 valid hours recorded</span>
          </div>
          <span className="rounded-full border border-signal/50 bg-signal/15 px-3 py-0.5 font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-red-200">
            Retrospective · Not for production scoring
          </span>
        </div>
      </div>

      {/* DATA STORYTELLING — THREE ACTS */}
      <section aria-labelledby="numbers" className="bg-paper-grid border-b border-paper-line py-14 lg:py-16">
        <div className="mx-auto max-w-7xl px-4 lg:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4 border-b-2 border-ink pb-5">
            <div>
              <p className="eyebrow">Key numbers from the report</p>
              <h2 id="numbers" className="mt-1 font-serif text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
                The evidence in three acts
              </h2>
            </div>
            <p className="max-w-md text-sm text-ink-soft">
              Moving sequentially from raw administrative completeness to conditional severity comparisons and post-crash ranking performance.
            </p>
          </div>

          <div className="mt-8 grid gap-6 lg:grid-cols-12">
            {/* ACT I: COVERAGE */}
            <article className="plate flex flex-col justify-between p-6 lg:col-span-5">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-full bg-obsidian px-3 py-0.5 font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-white">
                    Act 01 · Completeness &amp; Timing
                  </span>
                  <span className="font-mono text-xs text-ink-faint">2004–2024</span>
                </div>
                <div className="mt-5 grid grid-cols-2 gap-4 border-b border-paper-line pb-5">
                  <div>
                    <p className="font-stat text-5xl font-bold leading-none text-ink tabular-nums sm:text-6xl">248,810</p>
                    <p className="mt-1.5 text-sm font-semibold text-ink">police-reported crashes</p>
                    <p className="mt-0.5 text-xs text-ink-faint">191 source fields · no duplicate IDs</p>
                  </div>
                  <div>
                    <p className="font-stat text-5xl font-bold leading-none text-accent tabular-nums sm:text-6xl">41.30%</p>
                    <p className="mt-1.5 text-sm font-semibold text-ink">02:00–02:59 reports with alcohol flag</p>
                    <p className="mt-0.5 text-xs text-ink-faint">vs 8.94% across all valid-hour reports</p>
                  </div>
                </div>
                <p className="mt-4 text-sm leading-relaxed text-ink-soft">
                  From 2016–2024, <strong>86,357 of 103,890</strong> modern-era reports carry a known severity outcome (83.12%); the remaining{' '}
                  <strong>17,533 unknown outcomes</strong> are retained separately rather than forced into non-severe counts.
                </p>
              </div>
              <div className="mt-5 flex items-center gap-2 rounded-lg bg-paper-well px-3.5 py-2.5 text-xs text-ink-soft">
                <ShieldAlert aria-hidden className="h-4 w-4 shrink-0 text-warn" />
                <span>Structural breaks in 2016 and 2024 prohibit naive 21-year severity comparisons.</span>
              </div>
            </article>

            {/* ACT II: CONDITIONAL SHARES & ODDS RATIOS */}
            <article className="plate flex flex-col justify-between p-6 lg:col-span-7">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-full bg-signal px-3 py-0.5 font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-white">
                    Act 02 · Common-Era Comparisons
                  </span>
                  <span className="font-mono text-xs text-ink-faint">2016–2023 · n = 77,476</span>
                </div>

                <div className="mt-5 grid gap-5 sm:grid-cols-3">
                  <div>
                    <p className="font-stat text-5xl font-bold leading-none text-ink tabular-nums">77,476</p>
                    <p className="mt-1 text-xs font-semibold text-ink">common-era known outcomes</p>
                    <p className="text-xs text-ink-faint">3,233 serious/fatal (4.17%)</p>
                  </div>
                  <div>
                    <p className="font-stat text-5xl font-bold leading-none text-signal tabular-nums">26.87%</p>
                    <p className="mt-1 text-xs font-semibold text-ink">serious/fatal share, hit pedestrian</p>
                    <p className="text-xs text-ink-faint">496 of 1,846 reported, known-severity</p>
                  </div>
                  <div>
                    <p className="font-stat text-5xl font-bold leading-none text-accent-dark tabular-nums">10.633</p>
                    <p className="mt-1 text-xs font-semibold text-ink">adjusted OR, hit pedestrian vs angle</p>
                    <p className="text-xs text-ink-faint">HC0 95% CI 9.347–12.095</p>
                  </div>
                </div>

                {/* Proportional collision comparison graphic */}
                <div className="mt-6 space-y-2.5 rounded-xl border border-paper-line bg-paper p-4">
                  <p className="font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-ink-faint">
                    Serious/fatal share among reported, known-severity crashes (2016–2023)
                  </p>
                  {COLLISION_SHARES.map((row) => (
                    <div key={row.label} className="grid grid-cols-[6.75rem_1fr_3.5rem] items-center gap-3 text-xs">
                      <span className="font-semibold text-ink">{row.label}</span>
                      <div className="h-2.5 overflow-hidden rounded-full bg-paper-well" title={row.note}>
                        <div className={`h-full rounded-full ${row.tone}`} style={{ width: `${(row.pct / 30) * 100}%` }} />
                      </div>
                      <span className="text-right font-mono font-semibold text-ink tabular-nums">{row.pct.toFixed(2)}%</span>
                    </div>
                  ))}
                  <p className="pt-1 text-[0.72rem] text-ink-faint">
                    Conditional shares among reported crashes only — association, not causation, and not a per-trip risk rate.
                  </p>
                </div>
              </div>
            </article>

            {/* ACT III: MODEL RANKING & BOUNDARY LEDGER */}
            <article className="col-span-full rounded-2xl border border-obsidian-border bg-obsidian p-6 text-white shadow-elevated lg:p-8">
              <div className="grid gap-8 lg:grid-cols-12 lg:items-center">
                <div className="lg:col-span-5">
                  <span className="rounded-full border border-teal-400/40 bg-teal-400/15 px-3 py-0.5 font-mono text-[0.68rem] font-semibold uppercase tracking-wider text-teal-200">
                    Act 03 · Post-Crash Ranking
                  </span>
                  <div className="mt-4 flex items-baseline gap-4">
                    <p className="font-stat text-6xl font-extrabold leading-none text-teal-300 tabular-nums sm:text-7xl">
                      0.1548
                    </p>
                    <p className="font-mono text-xs uppercase tracking-wider text-white/60">
                      Best Average Precision<br />vs 4.44% prevalence
                    </p>
                  </div>
                  <p className="mt-3 font-semibold text-white">
                    Histogram Gradient Boosting + collision (2022–2024 evaluation, n = 27,697; smoothed lookup AP 0.1136)
                  </p>
                  <p className="mt-2 text-sm leading-relaxed text-white/75">
                    Ranking gains over baseline are real but modest, and the strongest signal — collision type — is recorded <em>after</em> the crash occurs.
                    All classifiers remain <code className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-xs text-red-200">NOT_APPROVED_FOR_PRODUCTION</code>.
                  </p>
                </div>

                <div className="grid gap-4 sm:grid-cols-2 lg:col-span-7">
                  <div className="rounded-xl border border-teal-500/30 bg-obsidian-surface p-5">
                    <p className="flex items-center gap-2 font-serif text-base font-semibold text-teal-300">
                      <CheckCircle2 aria-hidden className="h-4 w-4 shrink-0" /> What these records support
                    </p>
                    <ul className="mt-3 list-disc space-y-1.5 pl-4 text-sm text-white/80">
                      <li>Extract integrity, field missingness &amp; 2016/2024 coding breaks</li>
                      <li>Conditional serious/fatal shares within reported 2016–2023 crashes</li>
                      <li>Retrospective ranking of already-reported crash severity</li>
                    </ul>
                  </div>
                  <div className="rounded-xl border border-signal/40 bg-obsidian-surface p-5">
                    <p className="flex items-center gap-2 font-serif text-base font-semibold text-red-300">
                      <Ban aria-hidden className="h-4 w-4 shrink-0" /> Where the records stop
                    </p>
                    <ul className="mt-3 list-disc space-y-1.5 pl-4 text-sm text-white/80">
                      <li>Risk per trip, vehicle-mile, or road segment (no exposure data)</li>
                      <li>Causal claims about lighting, time, or roadway factors</li>
                      <li>Site hotspot verification or live pre-crash prediction</li>
                    </ul>
                  </div>
                </div>
              </div>
            </article>
          </div>
        </div>
      </section>

      {/* MAIN CONTENT BODY */}
      <div className="mx-auto max-w-7xl space-y-16 px-4 py-12 lg:px-8 lg:py-16">
        {/* FINDINGS & READING DISCIPLINE */}
        <section aria-labelledby="findings" className="grid gap-8 lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] lg:items-start">
          <div className="plate p-6 sm:p-8">
            <p className="eyebrow">Synthesis</p>
            <h2 id="findings" className="mt-1 font-serif text-2xl font-semibold text-ink sm:text-3xl">
              Key findings — each with its boundary
            </h2>
            <div className="report-prose mt-4" dangerouslySetInnerHTML={{ __html: findingsHtml }} />
            <p className="mt-6 border-t border-paper-line pt-4 text-sm">
              Full wording: <Link className="link" to="/conclusion#sec-6-1">§6.1 Findings and implications</Link>.
            </p>
          </div>

          <div className="lg:sticky lg:top-32">
            <Callout kind="caution" title="How to read these results">
              <ul className="list-disc space-y-2.5 pl-5">
                <li>Counts and shares describe <em>reported</em> crashes; no traffic-exposure denominator exists, so nothing here is a risk per trip or per mile.</li>
                <li>Associations are not causes. Odds ratios are conditional on the fields recorded.</li>
                <li>The classifiers rank the severity of crashes that already happened; they do not predict whether or where a crash will occur.</li>
                <li>Maps show historical concentration of reports, not verified dangerous sites.</li>
              </ul>
            </Callout>
          </div>
        </section>

        {/* CHAPTER DOSSIER GRID */}
        <section aria-labelledby="chapters">
          <div className="flex flex-wrap items-end justify-between gap-4 border-b-2 border-ink pb-4">
            <div>
              <p className="eyebrow">Full publication</p>
              <h2 id="chapters" className="mt-1 font-serif text-3xl font-semibold text-ink">
                The report, chapter by chapter
              </h2>
            </div>
            <Link to="/report" className="link text-sm">
              Open the 68-page PDF reader →
            </Link>
          </div>

          <div className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {CHAPTERS.map((c) => (
              <Link
                key={c.to}
                to={c.to}
                className="card group relative flex flex-col justify-between overflow-hidden p-6 transition-all duration-150 hover:-translate-y-1 hover:border-ink hover:shadow-plate motion-reduce:transition-none"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-stat text-4xl font-extrabold leading-none text-ink/15 transition-colors group-hover:text-signal">
                      {c.n}
                    </span>
                    <span className="rounded-full border border-paper-line bg-paper px-2.5 py-0.5 font-mono text-[0.7rem] font-medium text-ink-soft">
                      {c.pages}
                    </span>
                  </div>
                  <p className="mt-3 font-serif text-xl font-semibold text-ink group-hover:text-signal-dark">
                    {c.title}
                  </p>
                  <p className="mt-2 text-sm leading-relaxed text-ink-soft">{c.text}</p>
                </div>
                <span className="mt-5 inline-flex items-center gap-1.5 font-mono text-xs font-semibold uppercase tracking-wider text-accent-dark group-hover:text-signal">
                  Read chapter <ArrowRight aria-hidden className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" />
                </span>
              </Link>
            ))}

            <Link
              to="/appendices"
              className="card group flex flex-col justify-between gap-4 border-ink/20 bg-paper-well/65 p-6 transition-all duration-150 hover:-translate-y-0.5 hover:border-ink hover:shadow-plate sm:col-span-2 sm:flex-row sm:items-center lg:col-span-3"
            >
              <div>
                <div className="flex items-center gap-2.5">
                  <span className="rounded-full bg-obsidian px-3 py-0.5 font-mono text-xs font-semibold uppercase tracking-wider text-white">
                    Appendices A–H
                  </span>
                  <span className="font-mono text-xs text-ink-faint">pp. 48–65</span>
                </div>
                <p className="mt-2 font-serif text-xl font-semibold text-ink group-hover:text-signal-dark">
                  Variable definitions, annual ledgers &amp; full category tables
                </p>
                <p className="mt-1 max-w-4xl text-sm text-ink-soft">
                  Variable definitions, annual outcome coverage, conditional severity, statistical methods, geography, model evaluation,
                  reproducibility and platform design.
                </p>
              </div>
              <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-ink bg-white px-4 py-2 text-sm font-semibold text-ink transition-colors group-hover:bg-obsidian group-hover:text-white">
                Open appendices <ArrowRight aria-hidden className="h-4 w-4" />
              </span>
            </Link>
          </div>
        </section>

        {/* WORKSPACE & READER MODES */}
        <section aria-labelledby="features" className="grid gap-5 md:grid-cols-3">
          <h2 id="features" className="sr-only">What you can do here</h2>
          <div className="card p-6">
            <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-accent-soft text-accent-dark">
              <BarChart3 aria-hidden className="h-5 w-5" />
            </div>
            <p className="mt-4 font-serif text-lg font-semibold text-ink">Interactive figures</p>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
              Hover for exact values and denominators. Zoom to explore and use Report view to restore the published default.
            </p>
          </div>

          <div className="card p-6">
            <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-signal-soft text-signal-dark">
              <BookOpen aria-hidden className="h-5 w-5" />
            </div>
            <p className="mt-4 font-serif text-lg font-semibold text-ink">The original report</p>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">
              A page-turning reader for the 68-page PDF with outline jump, clickable internal links, zoom, fullscreen and download, plus a plain
              scrolling view.
            </p>
          </div>

          <div className="card border-accent/40 bg-obsidian p-6 text-white shadow-elevated">
            <div className="flex items-center justify-between gap-2">
              <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-accent text-white">
                <FlaskConical aria-hidden className="h-5 w-5" />
              </div>
              <span className="rounded-full border border-teal-400/40 bg-teal-400/15 px-2.5 py-0.5 font-mono text-[0.68rem] text-teal-200">
                Separate tool
              </span>
            </div>
            <p className="mt-4 font-serif text-lg font-semibold text-white">EDAgent — analyse your own data</p>
            <p className="mt-1.5 text-sm leading-relaxed text-white/75">
              An isolated telemetry workspace: upload a CSV, TSV, JSON or Excel file for quality checks, full-table row search, configurable charts,
              optional grounded chat and exportable reports.
            </p>
            <Link className="mt-4 inline-flex items-center gap-1.5 font-mono text-xs font-semibold uppercase tracking-wider text-teal-300 hover:text-white" to="/edagent">
              Launch EDAgent <ArrowUpRight aria-hidden className="h-4 w-4" />
            </Link>
          </div>
        </section>
      </div>
    </div>
  );
}

import { Link } from 'react-router-dom';
import { BookOpen, Database, FileCode2, Download, ExternalLink, Library, Presentation } from 'lucide-react';
import { DATA_BASE, useJson } from '../lib/data';
import { Badge, ErrorNote, Spinner } from '../components/ui';

type PublishedFile = { path: string; access: string };
type SiteManifest = { run_id: string; published_files: PublishedFile[] };

function Card({
  num,
  icon: Icon,
  title,
  tag,
  children,
}: {
  num: string;
  icon: typeof BookOpen;
  title: string;
  tag: string;
  children: React.ReactNode;
}) {
  return (
    <section className="plate flex flex-col p-6" aria-labelledby={`res-${title}`}>
      <div className="flex items-start justify-between gap-3 border-b border-paper-line pb-4">
        <div className="flex items-center gap-3">
          <span className="font-stat text-3xl font-bold leading-none text-signal">{num}</span>
          <span className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-obsidian text-white">
            <Icon aria-hidden className="h-5 w-5" />
          </span>
          <h2 id={`res-${title}`} className="font-serif text-xl font-semibold text-ink">
            {title}
          </h2>
        </div>
        <Badge tone="accent">{tag}</Badge>
      </div>
      <div className="mt-4 flex flex-1 flex-col gap-3 text-[0.95rem] leading-relaxed text-ink-soft">{children}</div>
    </section>
  );
}

const PublisherLink = ({ href, children }: { href: string; children: React.ReactNode }) => (
  <a className="link" href={href} target="_blank" rel="noreferrer">
    {children}
    <ExternalLink aria-hidden className="ml-0.5 inline h-3 w-3" />
    <span className="sr-only"> (opens in a new tab)</span>
  </a>
);

const datasetUrl = 'https://data.wprdc.org/dataset/allegheny-county-crash-data';
const dictionaryUrl = 'https://gis.penndot.gov/gishub/crashZip/Open%20Data%20Portal%20Data%20Dictionary%20%2807-24%29.pdf';
const groups = [
  ['figure_data', 'Chart data'], ['tables', 'Descriptive and supporting data'], ['statistics', 'Statistical models and tests'],
  ['spatial', 'Fixed-grid maps and coordinate screening'], ['model_metrics', 'Model evaluation and calibration'],
];

// Static files in web/public/presentations. The HTML deck is self-contained, so it opens standalone in a new tab
// (no site chrome); the PDFs are offered as downloads.
const PRESENTATIONS_BASE = '/presentations';
const decks = [
  { file: '8B_Presentation_Final.html', title: 'Final presentation', kind: 'HTML', size: '3.1 MB', open: true },
  { file: '8B_Presentation_Final.pdf', title: 'Final presentation', kind: 'PDF', size: '3.5 MB', open: false },
  { file: '8B_Presentation_35_Slides.pdf', title: 'Presentation, 35-slide version', kind: 'PDF', size: '1.8 MB', open: false },
];

function Presentations() {
  return (
    <ul className="space-y-3">
      {decks.map(({ file, title, kind, size, open }) => (
        <li className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-paper-line bg-paper/60 p-3.5" key={file}>
          <span className="font-semibold text-ink">
            {title} <span className="font-mono text-xs font-normal text-ink-soft">{kind} · {size}</span>
          </span>
          {open ? (
            <a className="btn-primary" href={`${PRESENTATIONS_BASE}/${file}`} target="_blank" rel="noreferrer">
              <ExternalLink aria-hidden className="h-4 w-4" /> Open in a new tab
              <span className="sr-only"> (opens the slides on their own page)</span>
            </a>
          ) : (
            <a className="btn-secondary" href={`${PRESENTATIONS_BASE}/${file}`} download>
              <Download aria-hidden className="h-4 w-4" /> Download PDF
            </a>
          )}
        </li>
      ))}
    </ul>
  );
}

function SupportingData() {
  const { data, loading, error } = useJson<SiteManifest>('site_manifest.json');
  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (loading || !data) return <Spinner label="Loading supporting datasets…" />;
  return (
    <div className="space-y-3">
      <p>
        Aggregate exports from{' '}
        <code className="rounded bg-paper-well px-1.5 py-0.5 font-mono text-xs text-ink">{data.run_id}</code>.
      </p>
      {groups.map(([prefix, title]) => (
        <details className="rounded-xl border border-paper-line bg-paper/60 p-3.5" key={prefix}>
          <summary className="cursor-pointer font-semibold text-ink">{title}</summary>
          <ul className="mt-2.5 space-y-1.5 border-t border-paper-line pt-2.5 text-sm">
            {data.published_files.filter((file) => file.path.startsWith(prefix + '/')).map((file) => (
              <li className="break-all" key={file.path}>
                <a className="link font-mono text-xs" href={DATA_BASE + '/' + file.path} download>{file.path.split('/').pop()}</a>
              </li>
            ))}
          </ul>
        </details>
      ))}
      <a className="link inline-block pt-1 text-sm" href={DATA_BASE + '/site_manifest.json'} download>
        Download the manifest with access classifications and checksums
      </a>
    </div>
  );
}

export function ResourcesPage() {
  return (
    <div>
      <header className="bg-survey-grid border-b border-obsidian-border text-white">
        <div className="mx-auto max-w-7xl px-4 py-10 lg:px-8">
          <span className="inline-flex items-center gap-2 rounded-full border border-signal/50 bg-signal/15 px-3 py-0.5 font-mono text-[0.7rem] font-semibold uppercase tracking-[0.14em] text-red-200">
            Primary artifacts &amp; attribution
          </span>
          <h1 className="mt-2 font-serif text-3xl font-semibold tracking-tight text-white sm:text-5xl">Resources</h1>
          <p className="mt-2 max-w-3xl text-lg leading-relaxed text-white/75">
            The final report, submission notebook, supporting numerical datasets and source references.
          </p>
        </div>
      </header>

      <div className="mx-auto max-w-7xl px-4 py-10 lg:px-8">
        <div className="grid gap-6 lg:grid-cols-2">
          <Card num="01" icon={BookOpen} title="Final report" tag="PDF · 68 pp · 9.1 MB">
            <p>Exploratory Data Analysis on Road Accidents in Allegheny County, Pennsylvania. Group B8, IT 462, 1 December 2026. PDF, 68 pages.</p>
            <div className="mt-auto flex flex-wrap gap-2.5 pt-3">
              <Link className="btn-primary" to="/report">Open in the reader</Link>
              <a className="btn-secondary" href={DATA_BASE + '/resources/Final_B8_Submission.pdf'} download>
                <Download aria-hidden className="h-4 w-4" /> Download PDF
              </a>
            </div>
          </Card>

          <Card num="02" icon={FileCode2} title="Submission notebook" tag="Jupyter · 4.6 MB">
            <p>
              The executed Jupyter notebook for this project (
              <code className="rounded bg-paper-well px-1.5 py-0.5 font-mono text-xs text-ink">EDA_IT462_Submission_IPYNB.ipynb</code>
              ), exactly as submitted. The data comes from the public WPRDC Allegheny County Crash Data release.
            </p>
            <p>
              Run details and evidence are documented in <Link className="link" to="/appendices#sec-G">Appendix G</Link>.
            </p>
            <div className="mt-auto flex flex-wrap gap-2.5 pt-3">
              <a className="btn-primary" href={DATA_BASE + '/resources/EDA_IT462_Submission_IPYNB.ipynb'} download>
                <Download aria-hidden className="h-4 w-4" /> Download .ipynb
              </a>
            </div>
          </Card>

          <Card num="03" icon={Database} title="Supporting datasets" tag="98 aggregate CSVs">
            <SupportingData />
          </Card>

          <Card num="04" icon={Library} title="Sources" tag="WPRDC · CC0">
            <ul className="list-disc space-y-2 pl-5">
              <li><PublisherLink href={datasetUrl}>Allegheny County Crash Data (WPRDC)</PublisherLink></li>
              <li><PublisherLink href={datasetUrl + '/resource/2c13021f-74a9-4289-a1e5-fe0472c89881'}>Source resource and publisher downloads</PublisherLink></li>
              <li><PublisherLink href={dictionaryUrl}>PennDOT Open Data Portal dictionary</PublisherLink></li>
              <li><Link className="link" to="/appendices#sec-H">Appendix H</Link> describes the platform and EDAgent.</li>
              <li><Link className="link" to="/report?page=68">References in the final report</Link></li>
            </ul>
          </Card>

          <Card num="05" icon={Presentation} title="Presentations" tag="Group B8 · slides">
            <Presentations />
          </Card>
        </div>
      </div>
    </div>
  );
}

import { Link } from 'react-router-dom';
import { BookOpen, Database, FileCode2, Download, ExternalLink, Library } from 'lucide-react';
import { DATA_BASE, useJson } from '../lib/data';
import { ErrorNote, Spinner } from '../components/ui';

type PublishedFile = { path: string; access: string };
type SiteManifest = { run_id: string; published_files: PublishedFile[] };

function Card({ icon: Icon, title, children }: { icon: typeof BookOpen; title: string; children: React.ReactNode }) {
  return (
    <section className="card flex flex-col p-5 sm:p-6">
      <h2 className="flex items-center gap-2 font-serif text-xl font-semibold">
        <Icon aria-hidden className="h-5 w-5 text-accent" /> {title}
      </h2>
      <div className="mt-3 flex flex-1 flex-col gap-2 text-[0.95rem] leading-relaxed text-ink-soft">{children}</div>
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

function SupportingData() {
  const { data, loading, error } = useJson<SiteManifest>('site_manifest.json');
  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (loading || !data) return <Spinner label="Loading supporting datasets…" />;
  return (
    <div className="space-y-3">
      <p>Aggregate exports from <code>{data.run_id}</code>.</p>
      {groups.map(([prefix, title]) => (
        <details className="rounded-md border border-paper-line p-3" key={prefix}>
          <summary className="cursor-pointer font-semibold text-ink">{title}</summary>
          <ul className="mt-2 space-y-2">
            {data.published_files.filter((file) => file.path.startsWith(prefix + '/')).map((file) => (
              <li className="break-all" key={file.path}><a className="link" href={DATA_BASE + '/' + file.path} download>{file.path.split('/').pop()}</a></li>
            ))}
          </ul>
        </details>
      ))}
      <a className="link self-start" href={DATA_BASE + '/site_manifest.json'} download>Download the manifest with access classifications and checksums</a>
    </div>
  );
}

export function ResourcesPage() {
  return (
    <div className="mx-auto max-w-7xl px-4 py-8 lg:px-8 lg:py-10">
      <h1 className="font-serif text-3xl font-semibold sm:text-4xl">Resources</h1>
      <p className="mt-2 max-w-3xl text-lg leading-relaxed text-ink-soft">The final report, supporting numerical datasets and source references.</p>

      <div className="mt-8 grid gap-5 lg:grid-cols-2">
        <Card icon={BookOpen} title="Final report">
          <p>Exploratory Data Analysis on Road Accidents in Allegheny County, Pennsylvania. Group B8, IT 462, 1 December 2026. PDF, 68 pages.</p>
          <div className="mt-auto flex flex-wrap gap-2 pt-2">
            <Link className="btn-primary" to="/report">Open in the reader</Link>
            <a className="btn-secondary" href={DATA_BASE + '/resources/Final_B8_Submission.pdf'} download>
              <Download aria-hidden className="h-4 w-4" /> Download PDF
            </a>
          </div>
        </Card>
        <Card icon={FileCode2} title="Submission notebook">
          <p>The executed Jupyter notebook for this project, exactly as submitted. The data comes from the public WPRDC Allegheny County Crash Data release.</p>
          <p>Run details and evidence are documented in <Link className="link" to="/appendices#sec-G">Appendix G</Link>.</p>
          <div className="mt-auto flex flex-wrap gap-2 pt-2">
            <a className="btn-primary" href={DATA_BASE + '/resources/EDA_IT462_Submission_IPYNB.ipynb'} download>
              <Download aria-hidden className="h-4 w-4" /> Download .ipynb
            </a>
          </div>
        </Card>
        <Card icon={Database} title="Supporting datasets"><SupportingData /></Card>
        <Card icon={Library} title="Sources">
          <ul className="list-disc space-y-2 pl-5">
            <li><PublisherLink href={datasetUrl}>Allegheny County Crash Data (WPRDC)</PublisherLink></li>
            <li><PublisherLink href={datasetUrl + '/resource/2c13021f-74a9-4289-a1e5-fe0472c89881'}>Source resource and publisher downloads</PublisherLink></li>
            <li><PublisherLink href={dictionaryUrl}>PennDOT Open Data Portal dictionary</PublisherLink></li>
            <li><Link className="link" to="/appendices#sec-H">Appendix H</Link> describes the platform and EDAgent.</li>
            <li><Link className="link" to="/report?page=68">References in the final report</Link></li>
          </ul>
        </Card>
      </div>
    </div>
  );
}

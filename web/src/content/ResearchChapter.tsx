import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { FigureFrame } from '../components/FigureFrame';
import { ReportFigure } from '../research/figures';
import { ChapterLayout, S, toc } from './layout';
import report from './report-v7.json';

type Block =
  | { kind: 'heading'; id: string; number: string; title: string; major: boolean }
  | { kind: 'prose'; html: string }
  | { kind: 'figure'; asset: string; label: string; caption: string }
  | { kind: 'table'; label: string; caption: string; rows: string[][] };
type Chapter = { title: string; page: number; blocks: Block[] };
const chapters: Record<string, Chapter> = report.chapters as Record<string, Chapter>;
const chapterRoutes = ['/introduction', '/data-cleaning', '/visualization', '/feature-engineering', '/model-fitting', '/conclusion'];
const appendixNumbers = 'ABCDEFGH'.split('');

function ReportTable({ label, caption, rows: [heading, ...rows] }: Extract<Block, { kind: 'table' }>) {
  return (
    <FigureFrame kind="Table" label={label} caption={caption}>
      <div className="overflow-x-auto rounded-xl border border-ink/15 bg-white shadow-sm" tabIndex={0} role="region" aria-label={label}>
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">{label}. {caption}</caption>
          <thead className="bg-obsidian text-white">
            <tr>
              {heading.map((cell, i) => (
                <th
                  key={i}
                  scope="col"
                  className="px-4 py-3 text-left font-mono text-[0.72rem] font-semibold uppercase tracking-wider text-white/90"
                  dangerouslySetInnerHTML={{ __html: cell }}
                />
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-paper-line">
            {rows.map((row, i) => (
              <tr className="transition-colors odd:bg-white even:bg-paper/65 hover:bg-accent-soft/45" key={i}>
                {row.map((cell, j) => (
                  <td
                    key={j}
                    className="min-w-16 px-4 py-2.5 align-top text-ink tabular-nums"
                    dangerouslySetInnerHTML={{ __html: cell }}
                  />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </FigureFrame>
  );
}

// HTML comes from the checked-in transcription of the final report. Uploaded files use EDAgent.
function renderBlock(block: Block, key: number) {
  switch (block.kind) {
    case 'prose': return <div key={key} className="report-prose mb-4" dangerouslySetInnerHTML={{ __html: block.html }} />;
    case 'figure': return <ReportFigure key={key} asset={block.asset} label={block.label} caption={block.caption} />;
    case 'table': return <ReportTable key={key} {...block} />;
    case 'heading': return <h3 key={key} id={block.id} className="mb-3 mt-8 scroll-mt-32 border-b border-paper-line pb-1.5 font-serif text-xl font-semibold text-ink">{block.number} {block.title}</h3>;
  }
}

function ChapterBody({ chapter }: { chapter: Chapter }) {
  const sections: { heading?: Extract<Block, { kind: 'heading' }>; nodes: ReactNode[] }[] = [{ nodes: [] }];
  chapter.blocks.forEach((block, i) => {
    if (block.kind === 'heading' && block.major) sections.push({ heading: block, nodes: [] });
    else sections[sections.length - 1].nodes.push(renderBlock(block, i));
  });
  return <>{sections.map(({ heading, nodes }, i) => heading
    ? <S key={heading.id} number={heading.number} title={heading.title}>
      {nodes}
      {['6.3', 'H.3'].includes(heading.number) && <div className="mt-5 flex flex-wrap gap-2.5">
        <Link className="btn-secondary" to="/resources">Project downloads</Link>
        <Link className="btn-primary" to="/edagent">Open EDAgent</Link>
      </div>}
    </S>
    : <div key={i} className="mt-5">{nodes}</div>)}</>;
}

export function ResearchChapter({ number }: { number: number }) {
  const chapter = chapters[String(number)];
  const prev = number === 1 ? { to: '/', label: 'Overview' } : { to: chapterRoutes[number - 2], label: chapters[String(number - 1)].title };
  const next = number === 6 ? { to: '/appendices', label: 'Appendices' } : { to: chapterRoutes[number], label: chapters[String(number + 1)].title };
  const entries = chapter.blocks.flatMap((b): [string, string][] => b.kind === 'heading' && b.major ? [[b.number, b.title]] : []);
  const lastPage = number === 6 ? 47 : chapters[String(number + 1)].page - 1;
  return (
    <ChapterLayout eyebrow={'Chapter ' + number} title={chapter.title} toc={toc(entries)}
      pages={chapter.page + '–' + lastPage + ' (PDF)'} prev={prev} next={next}>
      <ChapterBody chapter={chapter} />
    </ChapterLayout>
  );
}

export function Appendices() {
  const entries = appendixNumbers.map((n): [string, string] => [n, chapters[n].title]);
  return (
    <ChapterLayout eyebrow="Appendices A–H" title="Appendices" toc={toc(entries)} pages="48–65 (PDF)"
      lead={report.appendicesLead} prev={{ to: '/conclusion', label: chapters['6'].title }} next={{ to: '/report', label: 'Final report' }}>
      {appendixNumbers.map((number) => (
        <section key={number} id={'sec-' + number} className="scroll-mt-32 border-t-2 border-ink/10 pt-9 first:border-t-0 first:pt-2">
          <div className="flex flex-wrap items-baseline gap-3">
            <span className="font-stat text-3xl font-bold leading-none text-signal">{number}</span>
            <h2 className="font-serif text-2xl font-semibold tracking-tight text-ink sm:text-[1.65rem]">
              Appendix {number}. {chapters[number].title}
            </h2>
          </div>
          <ChapterBody chapter={chapters[number]} />
        </section>
      ))}
    </ChapterLayout>
  );
}

import { ReactNode, useEffect, useRef, useState } from 'react';
import { NavLink, useLocation, Link } from 'react-router-dom';
import { Menu, X, FlaskConical, ArrowUpRight } from 'lucide-react';
import { ensureEDAgentWarmup } from '../edagent/warmup';

const TITLES: Record<string, string> = {
  '/': 'Overview',
  '/introduction': 'Introduction',
  '/data-cleaning': 'Data Cleaning',
  '/visualization': 'Visualization',
  '/feature-engineering': 'Feature Engineering',
  '/model-fitting': 'Model Fitting',
  '/conclusion': 'Conclusion & Future Scope',
  '/appendices': 'Appendices',
  '/report': 'Report',
  '/resources': 'Resources',
  '/edagent': 'EDAgent',
};

export const RESEARCH_TABS = [
  { to: '/', label: 'Overview', end: true },
  { to: '/introduction', label: '1 Introduction' },
  { to: '/data-cleaning', label: '2 Data Cleaning' },
  { to: '/visualization', label: '3 Visualization' },
  { to: '/feature-engineering', label: '4 Feature Engineering' },
  { to: '/model-fitting', label: '5 Model Fitting' },
  { to: '/conclusion', label: '6 Conclusion & Future Scope' },
  { to: '/appendices', label: 'Appendices' },
  { to: '/report', label: 'Report' },
  { to: '/resources', label: 'Resources' },
];

function ScrollManager() {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    if (!hash) {
      window.scrollTo(0, 0);
      return;
    }
    // Figures load asynchronously and can change the height above a deep link.
    const id = decodeURIComponent(hash.slice(1));
    const main = document.getElementById('main');
    if (!main) return;
    const align = () => document.getElementById(id)?.scrollIntoView({ block: 'start' });
    const observer = new ResizeObserver(align);
    const inputs = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const;
    const stop = () => {
      observer.disconnect();
      window.clearTimeout(timeout);
      inputs.forEach((event) => window.removeEventListener(event, stop));
    };
    const timeout = window.setTimeout(stop, 5000);
    observer.observe(main);
    inputs.forEach((event) => window.addEventListener(event, stop, { passive: true }));
    align();
    return stop;
  }, [pathname, hash]);
  return null;
}

const tabClass = ({ isActive }: { isActive: boolean }) =>
  `relative whitespace-nowrap rounded-full px-3 py-1.5 text-[0.82rem] font-medium tracking-tight transition-colors duration-100 motion-reduce:transition-none ${
    isActive
      ? 'bg-signal text-white font-semibold shadow-sm'
      : 'text-white/75 hover:bg-white/10 hover:text-white'
  }`;

export function Layout({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);

  // Warm up the EDAgent backend once when the site opens without blocking initial render.
  useEffect(() => {
    void ensureEDAgentWarmup();
  }, []);

  // Escape closes the mobile menu and returns focus to its toggle.
  const toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        toggle.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  // Distinct document title per route.
  useEffect(() => {
    const t = TITLES[pathname] ?? 'Page not found';
    document.title = pathname === '/' ? 'CrashCross — Allegheny County crash records, 2004–2024' : `${t} · CrashCross`;
  }, [pathname]);

  const isEdagent = pathname.startsWith('/edagent');
  const skip = () => {
    const main = document.getElementById('main');
    main?.focus();
    main?.scrollIntoView();
  };

  return (
    <div className="flex min-h-screen flex-col bg-paper text-ink">
      <button
        type="button"
        onClick={skip}
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-full focus:border-2 focus:border-signal focus:bg-obsidian focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white focus:shadow-elevated"
      >
        Skip to content
      </button>
      <ScrollManager />

      <header className="sticky top-0 z-40 border-t-[3px] border-signal border-b border-obsidian-border bg-obsidian text-white shadow-elevated">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 lg:px-8">
          <Link to="/" className="group flex items-center gap-3">
            <img src="/favicon.svg?v=2" alt="" className="h-9 w-9 rounded-lg border border-white/15 shadow-sm transition-transform group-hover:scale-105 motion-reduce:transition-none" />
            <span className="leading-tight">
              <span className="flex items-center gap-2.5 font-serif text-xl font-semibold tracking-tight text-white sm:text-2xl">
                CrashCross
                <span className="hidden rounded-full border border-white/15 bg-white/10 px-2.5 py-0.5 font-mono text-[0.65rem] font-medium uppercase tracking-widest text-white/80 sm:inline-block">
                  IT 462 · Group B8
                </span>
              </span>
              <span className="block text-xs text-white/60">
                Allegheny County crash records · 2004–2024 investigation
              </span>
            </span>
          </Link>

          <div className="flex items-center gap-2.5">
            <div className="hidden items-center gap-2.5 lg:flex">
              <span className="rounded-full border border-obsidian-border bg-obsidian-surface px-3 py-1 font-mono text-[0.72rem] text-white/75">
                <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full bg-signal align-middle" aria-hidden />
                248,810 records
              </span>
              <NavLink
                to="/edagent"
                className={({ isActive }) =>
                  `inline-flex items-center gap-1.5 rounded-full border px-4 py-1.5 text-sm font-semibold transition-all duration-150 motion-reduce:transition-none ${
                    isActive
                      ? 'border-accent bg-accent text-white shadow-sm'
                      : 'border-accent/60 bg-accent/20 text-teal-100 hover:border-accent hover:bg-accent hover:text-white'
                  }`
                }
              >
                <FlaskConical aria-hidden className="h-4 w-4" />
                <span>EDAgent</span>
                <ArrowUpRight aria-hidden className="h-3.5 w-3.5 opacity-80" />
              </NavLink>
            </div>

            <button
              ref={toggle}
              type="button"
              className="rounded-full border border-white/20 bg-obsidian-surface p-2 text-white hover:bg-white/10 lg:hidden"
              aria-expanded={open}
              aria-controls="mobile-nav"
              aria-label={open ? 'Close navigation' : 'Open navigation'}
              onClick={() => setOpen((o) => !o)}
            >
              {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>

        <nav
          aria-label="Research sections"
          className="border-t border-obsidian-border bg-obsidian-surface/95"
        >
          <div className="mx-auto hidden max-w-7xl items-center gap-1 overflow-x-auto px-4 py-2 lg:flex lg:px-8">
            {RESEARCH_TABS.map((t) => (
              <NavLink key={t.to} to={t.to} end={t.end} className={tabClass}>
                {t.label}
              </NavLink>
            ))}
          </div>
        </nav>

        {open && (
          <nav id="mobile-nav" aria-label="Site navigation" className="border-t border-obsidian-border bg-obsidian-surface px-4 py-4 shadow-elevated lg:hidden">
            <p className="mb-2 px-2 font-mono text-[0.68rem] font-semibold uppercase tracking-widest text-white/50">
              Research investigation
            </p>
            <ul className="grid gap-1">
              {RESEARCH_TABS.map((t) => (
                <li key={t.to}>
                  <NavLink
                    to={t.to}
                    end={t.end}
                    className={({ isActive }) =>
                      `block rounded-lg px-3.5 py-2 text-sm transition-colors ${
                        isActive ? 'bg-signal font-semibold text-white' : 'text-white/80 hover:bg-white/10 hover:text-white'
                      }`
                    }
                  >
                    {t.label}
                  </NavLink>
                </li>
              ))}
            </ul>
            <div className="mt-4 border-t border-obsidian-border pt-4">
              <p className="mb-2 px-2 font-mono text-[0.68rem] font-semibold uppercase tracking-widest text-teal-300/80">
                Separate workspace
              </p>
              <NavLink
                to="/edagent"
                className={({ isActive }) =>
                  `flex items-center justify-between rounded-lg border px-3.5 py-2.5 text-sm ${
                    isActive
                      ? 'border-accent bg-accent text-white font-semibold'
                      : 'border-accent/50 bg-accent/15 text-teal-100 font-medium'
                  }`
                }
              >
                <span className="flex items-center gap-2">
                  <FlaskConical aria-hidden className="h-4 w-4" />
                  EDAgent (analyse your own data)
                </span>
                <ArrowUpRight aria-hidden className="h-4 w-4 opacity-80" />
              </NavLink>
            </div>
          </nav>
        )}
      </header>

      <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
        {children}
      </main>

      <footer className="border-t-2 border-ink bg-obsidian text-white">
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-5 px-4 py-8 text-xs sm:flex-row sm:items-center lg:px-8">
          <div className="space-y-1.5">
            <p className="font-serif text-base font-semibold text-white">
              CrashCross · IT 462 Exploratory Data Analysis (Group B8)
            </p>
            <p className="text-white/65">
              Dhirubhai Ambani University · Source: WPRDC Allegheny County Crash Data (CC0) · Export{' '}
              <code className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[0.7rem] text-white/90">v7-20261130T171533Z</code>
            </p>
          </div>
          <p className="max-w-md rounded-lg border border-obsidian-border bg-obsidian-surface px-4 py-3 leading-relaxed text-white/75">
            {isEdagent
              ? 'EDAgent analyses only the file you upload in session memory; it never reads or modifies the Allegheny County research data.'
              : 'All research figures and tables reflect saved, verified analysis exports. Counts describe reported crashes, not exposure-adjusted risk.'}
          </p>
        </div>
      </footer>
    </div>
  );
}

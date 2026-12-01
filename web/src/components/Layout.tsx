import { ReactNode, useEffect, useRef, useState } from 'react';
import { NavLink, useLocation, Link } from 'react-router-dom';
import { Menu, X } from 'lucide-react';

const TITLES: Record<string, string> = {
  '/': 'Overview', '/introduction': 'Introduction', '/data-cleaning': 'Data Cleaning', '/visualization': 'Visualization',
  '/feature-engineering': 'Feature Engineering', '/model-fitting': 'Model Fitting', '/conclusion': 'Conclusion & Future Scope',
  '/appendices': 'Appendices', '/report': 'Report', '/resources': 'Resources', '/edagent': 'EDAgent',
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
  `whitespace-nowrap rounded-t-md border-b-2 px-2.5 py-2 text-[0.84rem] font-medium transition-colors motion-reduce:transition-none ${
    isActive ? 'border-accent text-accent-dark' : 'border-transparent text-ink-soft hover:border-paper-line hover:text-ink'
  }`;

export function Layout({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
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
      <button type="button" onClick={skip} className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2">
        Skip to content
      </button>
      <ScrollManager />
      <header className="sticky top-0 z-40 border-b border-paper-line bg-paper/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 pt-3 lg:px-8">
          <Link to="/" className="flex items-center gap-2.5">
            <img src="/favicon.svg" alt="" className="h-7 w-7" />
            <span className="leading-tight">
              <span className="block font-serif text-lg font-semibold text-ink">CrashCross</span>
              <span className="block text-xs text-ink-faint">Allegheny County crash records, 2004–2024 · IT 462 EDA</span>
            </span>
          </Link>
          <div className="flex items-center gap-2">
            <button
              ref={toggle}
              type="button"
              className="rounded-md p-2 text-ink-soft hover:bg-paper-line/50 lg:hidden"
              aria-expanded={open}
              aria-controls="mobile-nav"
              aria-label={open ? 'Close navigation' : 'Open navigation'}
              onClick={() => setOpen((o) => !o)}
            >
              {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>
        <nav aria-label="Research sections" className="mx-auto hidden max-w-7xl flex-wrap gap-x-0.5 px-4 pt-2 lg:flex lg:px-8">
          {RESEARCH_TABS.map((t) => (
            <NavLink key={t.to} to={t.to} end={t.end} className={tabClass}>
              {t.label}
            </NavLink>
          ))}
          <span aria-hidden className="mx-2 my-2 w-px bg-paper-line" />
          <NavLink to="/edagent" className={tabClass}>
            EDAgent
          </NavLink>
        </nav>
        {open && (
          <nav id="mobile-nav" aria-label="Site navigation" className="border-t border-paper-line px-4 py-2 lg:hidden">
            <ul className="grid gap-0.5">
              {[...RESEARCH_TABS, { to: '/edagent', label: 'EDAgent (analysis tool)', end: false }].map((t) => (
                <li key={t.to}>
                  <NavLink
                    to={t.to}
                    end={t.end}
                    className={({ isActive }) => `block rounded px-3 py-2 text-sm ${isActive ? 'bg-accent-soft font-semibold text-accent-dark' : 'text-ink-soft'}`}
                  >
                    {t.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        )}
        {!open && <div className="h-3 lg:hidden" />}
      </header>
      <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
        {children}
      </main>
      <footer className="border-t border-paper-line bg-white/60">
        <div className="mx-auto flex max-w-7xl flex-wrap justify-between gap-3 px-4 py-5 text-xs text-ink-faint lg:px-8">
          <p>
            Group B8 · IT 462 Exploratory Data Analysis · Dhirubhai Ambani University · Data: WPRDC Allegheny County Crash Data (CC0).
          </p>
          <p>
            {isEdagent
              ? 'EDAgent analyses only the file you upload; it is separate from the research results.'
              : 'Figures and tables are drawn from the project’s saved, verified analysis results.'}
          </p>
        </div>
      </footer>
    </div>
  );
}

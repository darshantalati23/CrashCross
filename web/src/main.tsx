import { StrictMode, Suspense, lazy } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Route, Routes, Link } from 'react-router-dom';
import './index.css';
import { Layout } from './components/Layout';
import { Spinner } from './components/ui';
import { EDAgentLoadingScreen } from './edagent/EDAgentStatus';
import { Overview } from './pages/Overview';

const research = () => import('./content/ResearchChapter');
const ResearchChapter = lazy(() => research().then((m) => ({ default: m.ResearchChapter })));
const Appendices = lazy(() => research().then((m) => ({ default: m.Appendices })));
const ReportPage = lazy(() => import('./pages/Report').then((m) => ({ default: m.ReportPage })));
const ResourcesPage = lazy(() => import('./pages/Resources').then((m) => ({ default: m.ResourcesPage })));
const EDAgentPage = lazy(() => import('./edagent/EDAgentPage').then((m) => ({ default: m.EDAgentPage })));

function NotFound() {
  return (
    <div className="mx-auto max-w-2xl px-4 py-16 text-center">
      <div className="plate p-8">
        <p className="font-stat text-6xl font-bold text-signal">404</p>
        <h1 className="mt-2 font-serif text-3xl font-semibold text-ink">Page not found</h1>
        <p className="mt-3 text-ink-soft">
          <Link className="link" to="/">Return to the overview</Link>.
        </p>
      </div>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <Layout>
        <Suspense fallback={<div className="mx-auto max-w-7xl px-4"><Spinner label="Loading page…" /></div>}>
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/introduction" element={<ResearchChapter key={1} number={1} />} />
            <Route path="/data-cleaning" element={<ResearchChapter key={2} number={2} />} />
            <Route path="/visualization" element={<ResearchChapter key={3} number={3} />} />
            <Route path="/feature-engineering" element={<ResearchChapter key={4} number={4} />} />
            <Route path="/model-fitting" element={<ResearchChapter key={5} number={5} />} />
            <Route path="/conclusion" element={<ResearchChapter key={6} number={6} />} />
            <Route path="/appendices" element={<Appendices />} />
            <Route path="/report" element={<ReportPage />} />
            <Route path="/resources" element={<ResourcesPage />} />
            <Route
              path="/edagent"
              element={
                <Suspense fallback={<EDAgentLoadingScreen />}>
                  <EDAgentPage />
                </Suspense>
              }
            />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Suspense>
      </Layout>
    </BrowserRouter>
  </StrictMode>,
);

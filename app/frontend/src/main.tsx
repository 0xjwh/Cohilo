import { useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { screens } from 'workspace:screens';
import { tabs, routeFor } from './route';
import { NativeScreen } from './shared/NativeScreen';
import { ReferencePanel } from './features/valuation/ReferencePanel';
import { Portfolio } from './features/portfolio/Portfolio';
import { WorkspaceSettings } from './shared/WorkspaceSettings';
import './workspace.css';

function Workspace() {
  const route = routeFor(window.location.pathname);
  useEffect(() => {
    const navigation = document.querySelector<HTMLElement>('.workspace-switcher');
    if (!navigation) return;
    const revealCurrentSection = () => {
      const current = navigation.querySelector<HTMLElement>('[aria-current]');
      if (!current) return;
      const viewport = navigation.getBoundingClientRect();
      const link = current.getBoundingClientRect();
      // Only scroll the navigation, preserving the user's position in their research.
      if (link.left < viewport.left) navigation.scrollLeft += link.left - viewport.left;
      else if (link.right > viewport.right) navigation.scrollLeft += link.right - viewport.right;
    };
    const observer = new ResizeObserver(revealCurrentSection);
    observer.observe(navigation);
    revealCurrentSection();
    return () => observer.disconnect();
  }, []);
  if (!route)
    return (
      <main>
        <h1>Page unavailable</h1>
        <a href="/dashboard/">Open Dashboard</a>
      </main>
    );
  const feature = screens[route.screen];
  return (
    <>
      <title>{feature.title}</title>
      <link rel="stylesheet" href={feature.css} precedence="feature" />
      <header className="workspace-header">
        <span className="workspace-name">Cohilo</span>
        <nav className="workspace-switcher" aria-label="Workspace sections">
          {tabs.map((tab) => (
            <a
              key={tab.key}
              href={'/' + tab.key + '/'}
              aria-current={tab.key === route.tab ? 'page' : undefined}
            >
              {tab.title}
            </a>
          ))}
        </nav>
        <WorkspaceSettings />
      </header>
      {route.tab === 'portfolio' ? <Portfolio /> : <NativeScreen screen={feature} />}
      {route.tab === 'valuation' && <ReferencePanel />}
    </>
  );
}

// Canonical dashboard configurations path keeps all relative native links valid.
if (location.pathname === '/dashboard/configurations/') {
  history.replaceState(null, '', '/dashboard/configurations' + location.search + location.hash);
}
document.documentElement.dataset.screen = routeFor(location.pathname)?.screen ?? '';
createRoot(document.getElementById('workspace-root')!).render(<Workspace />);

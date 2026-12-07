import type { ScreenKey } from 'workspace:screens';

export const tabs = [
  { key: 'dashboard', title: 'Dashboard' },
  { key: 'hub', title: 'Information Hub' },
  { key: 'valuation', title: 'Valuation Desk' },
  { key: 'portfolio', title: 'Portfolio' },
  { key: 'trading', title: 'Trading Coach' },
] as const;
export type Tab = (typeof tabs)[number]['key'];

export function routeFor(path: string): { tab: Tab; screen: ScreenKey } | null {
  const normalized = path.replace(/\/$/, '');
  if (normalized === '/dashboard/configurations')
    return { tab: 'dashboard', screen: 'configurations' };
  const tab = tabs.find((t) => '/' + t.key === normalized);
  return tab ? { tab: tab.key, screen: tab.key } : null;
}

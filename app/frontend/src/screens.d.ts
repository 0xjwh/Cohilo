declare module 'workspace:screens' {
  export type ScreenKey =
    | 'dashboard'
    | 'configurations'
    | 'hub'
    | 'valuation'
    | 'trading'
    | 'portfolio';
  export interface ScreenAsset {
    title: string;
    markup: string;
    css: string;
    script: string | null;
  }
  export const screens: Record<ScreenKey, ScreenAsset>;
}

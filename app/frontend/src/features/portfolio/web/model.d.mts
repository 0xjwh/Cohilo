export interface Asset {
  id: string;
  asset_class: string;
  label: string;
  value: number | null;
  quantity: number | null;
  value_currency: string | null;
  price_currency: string | null;
  unit_price: number | null;
  currency_status?: string;
  currency_basis?: string;
  source: { sheet: string; row: number; cells: { value?: string } };
  formulas?: Record<string, string>;
}
export interface Group {
  id: string;
  label: string;
  rows: Asset[];
  original_total: { value: number | null };
}
export interface Snapshot {
  status?: string;
  source: { filename: string; sha256: string; imported_date: string } | null;
  groups: Group[];
  planningYears: number[];
  original_summary: {
    label: string;
    value: number | null;
    sheet: string;
    cell: string;
  }[];
  source_fx_rates?: {
    from_currency: string;
    to_currency: string;
    rate: number;
  }[];
  issues: {
    id: string;
    title?: string;
    detail?: string;
    message?: string;
    source_cells?: string[];
  }[];
}
export type Workbook = Snapshot & { source: NonNullable<Snapshot["source"]> };
export interface PlanEntry {
  quantity: number | null;
  unit_price: number | null;
}
export type Draft = Record<string, Record<string, PlanEntry>>;
export const DRAFT_FORMAT: string;
export function legacyKey(fingerprint: string): string;
export function downloadDraft(snapshot: Snapshot, draft: Draft): void;
export function targetValue(row: Asset, entry?: PlanEntry): number | null;
export function equityMix(
  snapshot: Snapshot,
): { label: string; value: number; weight: number }[];
export function validatedDraft(value: unknown, snapshot: Snapshot): Draft;

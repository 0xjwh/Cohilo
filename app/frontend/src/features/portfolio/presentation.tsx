import type { Asset } from './web/model.mjs';

export type View = 'overview' | 'plan' | 'source';

const labels: Record<string, string> = {
  equity: 'Equities',
  crypto: 'Crypto',
  cash: 'Cash',
  real_estate: 'Property',
  debt: 'Liabilities',
};
export const groupOrder = Object.keys(labels);
export const groupName = (id: string) => labels[id] ?? id;
export const number = (value: number | null | undefined, digits = 2) =>
  typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('en-GB', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
    : '—';
export const units = (value: number | null) =>
  typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('en-GB', { maximumFractionDigits: 6 })
    : '—';
export const currency = (code: string | null, row: Asset) =>
  code
    ? code + (row.currency_status?.startsWith('inferred_') ? ' · inferred' : '')
    : 'Currency not set';
export function Money({
  value,
  code,
  row,
}: {
  value: number | null;
  code: string | null;
  row: Asset;
}) {
  return (
    <span className={'money' + (value !== null && value < 0 ? ' negative' : '')}>
      {number(value)}
      <small>{currency(code, row)}</small>
    </span>
  );
}

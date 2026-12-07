const isNumber = value => typeof value === 'number' && Number.isFinite(value);

export const DRAFT_FORMAT = 'research-portfolio-plan-v1';
export const legacyKey = fingerprint => DRAFT_FORMAT + ':' + fingerprint;

export function downloadDraft(snapshot, draft) {
  const fingerprint = snapshot.source.sha256;
  const data = {format: DRAFT_FORMAT, fingerprint, draft: validatedDraft(draft, snapshot)};
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type:'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'portfolio-plan-' + fingerprint.slice(0, 12) + '.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// A draft value uses only the user's two inputs. It never imports a quote or FX rate.
export function targetValue(row, entry) {
  if (!entry || !isNumber(entry.quantity) || !isNumber(entry.unit_price)) return null;
  if (entry.quantity < 0 || Math.abs(entry.quantity) > 1e15 || Math.abs(entry.unit_price) > 1e15) return null;
  if (row.asset_class === 'debt' ? entry.unit_price > 0 : entry.unit_price < 0) return null;
  const divisor = row.price_currency === 'GBX' ? 100 : 1;
  const value = entry.quantity * entry.unit_price / divisor;
  return Number.isFinite(value) ? value : null;
}

export function equityMix(snapshot) {
  const group = snapshot.groups.find(g => g.id === 'equity');
  const fx = snapshot.source_fx_rates?.find(rate => rate.from_currency === 'USD' && rate.to_currency === 'GBP');
  if (!group || !isNumber(fx?.rate) || !isNumber(group.original_total?.value)) return [];
  const entries = group.rows.map(row => {
    if (!isNumber(row.value)) return null;
    const value = row.value_currency === 'GBP' ? row.value :
      row.value_currency === 'USD' && row.source.row >= 2 && row.source.row <= 10 ? row.value * fx.rate : null;
    return isNumber(value) && value >= 0 ? {label: row.label, value} : null;
  });
  if (entries.some(value => value === null)) return [];
  const total = entries.reduce((sum, row) => sum + row.value, 0);
  if (total <= 0 || Math.abs(total - group.original_total.value) > 0.01) return [];
  entries.sort((a,b) => b.value - a.value);
  const visible = entries.slice(0,4);
  if (entries.length > 4) visible.push({label: 'Other equities', value: entries.slice(4).reduce((sum,row) => sum + row.value, 0)});
  return visible.map(row => ({...row, weight: row.value / total}));
}

export function validatedDraft(value, snapshot) {
  const result = {};
  if (!value || typeof value !== 'object' || Array.isArray(value)) return result;
  const rows = snapshot.groups.flatMap(group => group.rows);
  for (const year of snapshot.planningYears) {
    const candidate = value[String(year)];
    if (!candidate || typeof candidate !== 'object') continue;
    for (const row of rows) {
      const entry = candidate[row.id];
      if (!entry || typeof entry !== 'object') continue;
      const quantity = isNumber(entry.quantity) && entry.quantity >= 0 && entry.quantity <= 1e15 ? entry.quantity : null;
      const unit_price = isNumber(entry.unit_price) && Math.abs(entry.unit_price) <= 1e15 &&
        (row.asset_class === 'debt' ? entry.unit_price <= 0 : entry.unit_price >= 0) ? entry.unit_price : null;
      if (quantity !== null || unit_price !== null) {
        result[year] ??= {};
        result[year][row.id] = {quantity, unit_price};
      }
    }
  }
  return result;
}

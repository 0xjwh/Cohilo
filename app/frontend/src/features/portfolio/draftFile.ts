import { DRAFT_FORMAT, validatedDraft } from './web/model.mjs';
import type { Draft, Snapshot } from './web/model.mjs';
import type { paths } from '../../api/generated';
import type { JsonResponse } from '../../shared/http';

export const draftPath = '/portfolio/api/draft';
type DraftAPI = paths[typeof draftPath];
export type SavedDraft = JsonResponse<DraftAPI['get']>;
export type UpdatedDraft = JsonResponse<DraftAPI['put']>;
export type DraftRequest = DraftAPI['put']['requestBody']['content']['application/json'];
export { DRAFT_FORMAT } from './web/model.mjs';
const object = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value);

export function readDraftFile(raw: string, snapshot: Snapshot): Draft {
  const file: unknown = JSON.parse(raw);
  if (
    !object(file) ||
    file.format !== DRAFT_FORMAT ||
    !snapshot.source ||
    file.fingerprint !== snapshot.source.sha256
  ) {
    throw new Error('Choose a planning export for this workbook fingerprint.');
  }
  return readLegacyDraft(file.draft, snapshot);
}

export function readLegacyDraft(raw: unknown, snapshot: Snapshot): Draft {
  if (!object(raw)) throw new Error('Expected a draft containing planning years.');
  const clean = validatedDraft(raw, snapshot);
  const rows = new Set(snapshot.groups.flatMap((group) => group.rows.map((r) => r.id)));
  for (const [year, entries] of Object.entries(raw)) {
    if (!snapshot.planningYears.map(String).includes(year) || !object(entries))
      throw new Error('Unknown or invalid planning year.');
    for (const [id, entry] of Object.entries(entries)) {
      if (
        !rows.has(id) ||
        !object(entry) ||
        Object.keys(entry).length !== 2 ||
        !('quantity' in entry) ||
        !('unit_price' in entry)
      ) {
        throw new Error('Invalid holding in the draft.');
      }
      const checked = clean[year]?.[id] ?? { quantity: null, unit_price: null };
      if (checked.quantity !== entry.quantity || checked.unit_price !== entry.unit_price) {
        throw new Error('The draft contains a value outside the workbook’s planning rules.');
      }
    }
  }
  return clean;
}

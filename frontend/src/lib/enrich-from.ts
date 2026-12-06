import type {
	EnrichmentProviderResponse,
	RecordKindResponse,
	TypeSourceResponse
} from '$lib/api/client';
import { archivedKeys } from '$lib/schema-meta';
import type { AttributesSchema } from '$lib/schema-types';

// The "Enrich from" choices of an item type: which outside sources fill in its items, and the
// kind of record each searches. The field mapping travels with each choice; it is made when a
// match is reviewed, and changed or forgotten in the editor (`saved-mappings.ts`).

/** One source a type is enriched from, as the editor holds it. */
export type SourceRow = {
	provider: string;
	kind: string;
	mapping: Record<string, string>;
	/** The fields this source is preferred for, each with its place among those that name it. */
	fieldRank: Record<string, number>;
	/** Whether an administrator has the source turned on. */
	enabled: boolean;
};

export function rowsFromSources(sources: TypeSourceResponse[]): SourceRow[] {
	return sources.map((s) => ({
		provider: s.provider,
		kind: s.kind,
		mapping: { ...s.mapping },
		fieldRank: { ...s.field_rank },
		enabled: s.enabled
	}));
}

/** The sources that are on and not yet chosen: what "Add a source" offers. */
export function availableProviders(
	providers: EnrichmentProviderResponse[],
	rows: SourceRow[]
): EnrichmentProviderResponse[] {
	const chosen = new Set(rows.map((r) => r.provider));
	return providers.filter((p) => !chosen.has(p.key));
}

/** Choose a source, starting on the first kind of record it searches. */
export function addSource(rows: SourceRow[], provider: EnrichmentProviderResponse): SourceRow[] {
	if (rows.some((r) => r.provider === provider.key)) return rows;
	const kind = provider.kinds[0]?.key ?? '';
	return [...rows, { provider: provider.key, kind, mapping: {}, fieldRank: {}, enabled: true }];
}

export function setKind(rows: SourceRow[], provider: string, kind: string): SourceRow[] {
	return rows.map((r) => (r.provider === provider ? { ...r, kind } : r));
}

/** Move a source one place earlier (`-1`) or later (`1`); the first and last stay put. */
export function moveSource(rows: SourceRow[], provider: string, by: -1 | 1): SourceRow[] {
	const from = rows.findIndex((r) => r.provider === provider);
	const to = from + by;
	if (from < 0 || to < 0 || to >= rows.length) return rows;
	const moved = [...rows];
	[moved[from], moved[to]] = [moved[to], moved[from]];
	return moved;
}

export function removeSource(rows: SourceRow[], provider: string): SourceRow[] {
	return rows.filter((r) => r.provider !== provider);
}

/**
 * The kinds to offer for a chosen source: all it searches, and a kind it no longer offers when
 * that is what was saved, so opening the editor never changes the choice behind the person's back.
 */
export function kindChoices(
	provider: EnrichmentProviderResponse | undefined,
	chosen: string
): RecordKindResponse[] {
	const kinds = provider?.kinds ?? [];
	return kinds.some((k) => k.key === chosen) ? kinds : [...kinds, { key: chosen, label: chosen }];
}

export function sourcesChanged(before: SourceRow[], after: SourceRow[]): boolean {
	return JSON.stringify(before) !== JSON.stringify(after);
}

/**
 * The body that replaces a type's whole list. Given the type's field keys, a mapping to a field
 * it no longer has is left out, as the server refuses the list otherwise.
 */
export function sourcesRequest(rows: SourceRow[], fieldKeys?: ReadonlySet<string>) {
	const kept = (target: string) =>
		!fieldKeys || fieldKeys.has(target) || ['name', 'description', 'tags'].includes(target);
	return {
		sources: rows.map((r) => ({
			provider: r.provider,
			kind: r.kind,
			mapping: Object.fromEntries(Object.entries(r.mapping).filter(([, target]) => kept(target))),
			field_rank: Object.fromEntries(Object.entries(r.fieldRank).filter(([target]) => kept(target)))
		}))
	};
}

/** The field keys a type's items can be sent to, as the server counts them. */
export function liveFieldKeys(schema: AttributesSchema | null): Set<string> {
	const archived = archivedKeys(schema);
	return new Set(Object.keys(schema?.properties ?? {}).filter((key) => !archived.has(key)));
}

/** Whether the section appears: only when there is a source to choose or one already chosen. */
export function showSection(providers: EnrichmentProviderResponse[], rows: SourceRow[]): boolean {
	return providers.length > 0 || rows.length > 0;
}

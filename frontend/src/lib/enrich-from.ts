import type {
	EnrichmentProviderResponse,
	RecordKindResponse,
	TypeSourceResponse
} from '$lib/api/client';

// The "Enrich from" choices of an item type: which outside sources fill in its items, and the
// kind of record each searches. The field mapping travels with each choice untouched; it is
// proposed and edited when a match is reviewed, not here.

/** One source a type is enriched from, as the editor holds it. */
export type SourceRow = {
	provider: string;
	kind: string;
	mapping: Record<string, string>;
	/** Whether an administrator has the source turned on. */
	enabled: boolean;
};

export function rowsFromSources(sources: TypeSourceResponse[]): SourceRow[] {
	return sources.map((s) => ({
		provider: s.provider,
		kind: s.kind,
		mapping: { ...s.mapping },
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
	return [...rows, { provider: provider.key, kind, mapping: {}, enabled: true }];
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

/** The body that replaces a type's whole list. */
export function sourcesRequest(rows: SourceRow[]) {
	return {
		sources: rows.map((r) => ({ provider: r.provider, kind: r.kind, mapping: r.mapping }))
	};
}

/** Whether the section appears: only when there is a source to choose or one already chosen. */
export function showSection(providers: EnrichmentProviderResponse[], rows: SourceRow[]): boolean {
	return providers.length > 0 || rows.length > 0;
}

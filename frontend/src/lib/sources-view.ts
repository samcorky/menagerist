import type { EnrichmentProviderResponse, LookupRecordResponse } from '$lib/api/client';
import { kindKey } from '$lib/lookup-view';

// What the Sources page shows and asks: the kind in its address, the kinds to choose from, the
// lookup across every kind and the records a kind's list adds. Pure, so each rule has a test.

export type ChosenKind = {
	key: string;
	provider: string;
	kind: string;
	/** "Films". */
	label: string;
	/** "TMDB". */
	source: string;
};

/** The kind named in the address (`tmdb:movie`), or null for every kind or one no source has. */
export function chosenKind(
	value: string | null,
	providers: readonly EnrichmentProviderResponse[]
): ChosenKind | null {
	if (!value) return null;
	const at = value.indexOf(':');
	if (at <= 0) return null;
	const provider = providers.find((p) => p.key === value.slice(0, at));
	const kind = provider?.kinds.find((k) => k.key === value.slice(at + 1));
	if (!provider || !kind) return null;
	return {
		key: kindKey(provider.key, kind.key),
		provider: provider.key,
		kind: kind.key,
		label: kind.label,
		source: provider.label
	};
}

export type KindGroup = {
	/** "TMDB", or null when only one source is on and naming it says nothing more. */
	source: string | null;
	kinds: { key: string; label: string }[];
};

/**
 * The kinds to choose from, grouped by source. With one source on, "Films TMDB" says nothing
 * "Films" doesn't, so the group is left unnamed.
 */
export function kindGroups(providers: readonly EnrichmentProviderResponse[]): KindGroup[] {
	const named = providers.length > 1;
	return providers
		.filter((provider) => provider.kinds.length > 0)
		.map((provider) => ({
			source: named ? provider.label : null,
			kinds: provider.kinds.map((kind) => ({
				key: kindKey(provider.key, kind.key),
				label: kind.label
			}))
		}));
}

/** Every kind of every turned-on source: the page looks everywhere, not only where types look. */
export const everyKind = (providers: readonly EnrichmentProviderResponse[]) =>
	new Set(providers.flatMap((p) => p.kinds.map((k) => kindKey(p.key, k.key))));

/** The address's query for some words and a kind: `?q=dune&kind=tmdb%3Amovie`. */
export function sourcesQuery(text: string, kind: string | null): string {
	const params = new URLSearchParams();
	if (text) params.set('q', text);
	if (text && kind) params.set('kind', kind);
	const query = params.toString();
	return query ? `?${query}` : '';
}

/** The records shown, then the next page's, each record once. */
export function appendRecords(
	shown: readonly LookupRecordResponse[],
	more: readonly LookupRecordResponse[]
): LookupRecordResponse[] {
	const seen = new Set(shown.map((record) => record.external_id));
	return [...shown, ...more.filter((record) => !seen.has(record.external_id))];
}

/** "See all Films at TMDB". */
export const seeAllLabel = (group: { kind_label: string; provider_label: string }) =>
	`See all ${group.kind_label} at ${group.provider_label}`;

/**
 * How long the page waits after the last key before it searches. Each search asks every kind
 * at every source, within each source's rate, so it waits for a pause rather than every key.
 */
export const AUTO_SEARCH_DELAY_MS = 700;
/** Fewer characters than this match too much to be worth asking a source about. */
export const AUTO_SEARCH_MIN_LENGTH = 3;

/** Whether what is typed should be searched once the person pauses: enough of it, and new. */
export function searchesAsTyped(draft: string, searched: string): boolean {
	const words = draft.trim();
	return words.length >= AUTO_SEARCH_MIN_LENGTH && words !== searched;
}

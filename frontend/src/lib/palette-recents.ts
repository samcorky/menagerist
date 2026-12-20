// What a person searched for and opened from the search popup. It lives in the memory store,
// so it follows them to every device; this only says how the popup uses it.
import { memory } from '$lib/memory.svelte';

const SEARCHES = 'palette.searches';
const OPENED = 'palette.opened';

export type RecentOpened = {
	kind: 'item' | 'collection';
	ref: string;
	title: string;
	/** A collection's address segment; items have none. */
	slug?: string;
	/** An item's type slug, for its icon. */
	type?: string;
};

/** The newest searches, newest first. */
export const recentSearches = (): string[] =>
	memory.entries(SEARCHES).flatMap((entry) => (entry.value.text ? [entry.value.text] : []));

/** The newest opened results, newest first. */
export const recentOpened = (): RecentOpened[] =>
	memory.entries(OPENED).flatMap((entry) => {
		const { kind, ref, title, slug, type } = entry.value;
		if ((kind !== 'item' && kind !== 'collection') || !ref || title === undefined) return [];
		return [{ kind, ref, title, ...(slug ? { slug } : {}), ...(type ? { type } : {}) }];
	});

/** Remember a search; a repeat (ignoring case) moves up rather than doubling. */
export function rememberSearch(text: string): void {
	const query = text.trim();
	if (query !== '') memory.remember(SEARCHES, query.toLowerCase(), { text: query });
}

/** Remember an opened result, once each. */
export function rememberOpened(row: RecentOpened): void {
	const value: Record<string, string> = { kind: row.kind, ref: row.ref, title: row.title };
	if (row.slug) value.slug = row.slug;
	if (row.type) value.type = row.type;
	memory.remember(OPENED, `${row.kind}:${row.ref}`, value);
}

export function clearRecents(): void {
	memory.forgetAll(SEARCHES);
	memory.forgetAll(OPENED);
}

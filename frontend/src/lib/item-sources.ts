import type {
	EnrichNowResponse,
	ItemSourceLinkResponse,
	ItemSourceResponse
} from '$lib/api/client';
import { formatDay } from '$lib/format-date';

// What the item page shows for the outside sources its type is enriched from: for each, whether
// the item is matched to a record there, and the words for the buttons.

export function linkedTo(source: ItemSourceResponse): boolean {
	return source.link !== null;
}

/** When the source's values were applied, or, for a match alone, when its record was fetched. */
function linkStatus(label: string, link: ItemSourceLinkResponse): string {
	return link.applied_at
		? `Applied from ${label} on ${formatDay(link.applied_at)}`
		: `Linked to a record at ${label}, fetched ${formatDay(link.fetched_at)}`;
}

/** The status line and the name of the one action a source offers (also its accessible name). */
export function wordsFor(source: ItemSourceResponse): { status: string; action: string } {
	return source.link
		? {
				status: linkStatus(source.provider_label, source.link),
				action: `Unlink from ${source.provider_label}`
			}
		: {
				status: 'Not linked to a record yet',
				action: `Link to a record at ${source.provider_label}`
			};
}

/** The fields that still hold what a source gave, as a line; null where none do. */
export function gaveLine(source: ItemSourceResponse): string | null {
	return source.gave.length > 0 ? `Gave: ${source.gave.join(', ')}` : null;
}

/** Whether there are matches at two sources or more, to compare side by side. */
export function canCombine(sources: ItemSourceResponse[]): boolean {
	return sources.filter(linkedTo).length > 1;
}

/** Whether other records can be looked for: a link to go on, and a source still without one. */
export function canSuggest(sources: ItemSourceResponse[]): boolean {
	return sources.some(linkedTo) && !sources.every(linkedTo);
}

export function withLink(
	sources: ItemSourceResponse[],
	provider: string,
	link: ItemSourceLinkResponse
): ItemSourceResponse[] {
	return sources.map((s) => (s.provider === provider ? { ...s, link } : s));
}

export function withoutLink(sources: ItemSourceResponse[], provider: string): ItemSourceResponse[] {
	return sources.map((s) => (s.provider === provider ? { ...s, link: null, gave: [] } : s));
}

/**
 * The label of the search box: "Search films", "Search TV series". A kind's name starts with a
 * capital, which a sentence drops, unless the name starts with an acronym.
 */
export function searchLabel(kindLabel: string): string {
	const acronym = /^[A-Z]{2}/.test(kindLabel);
	return `Search ${acronym ? kindLabel : kindLabel.charAt(0).toLowerCase() + kindLabel.slice(1)}`;
}

/** The text a search starts from: the item's name, so a first look needs no typing. */
export function searchStart(name: string): string {
	return name.trim();
}

/** The buttons a source shows for an item, in order: what it can do now. */
export function actionsFor(source: ItemSourceResponse): ('link' | 'enrich' | 'unlink')[] {
	return ['enrich', linkedTo(source) ? 'unlink' : 'link'];
}

/** The name of the Enrich action for a source, which is also its accessible name. */
export function enrichLabel(source: ItemSourceResponse): string {
	return `Enrich from ${source.provider_label}`;
}

function plural(count: number, one: string, many: string): string {
	return count === 1 ? `1 ${one}` : `${count} ${many}`;
}

/** Names as a list a person reads: "A", "A and B", "A, B and C". */
function listed(names: string[]): string {
	if (names.length < 2) return names.join('');
	return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/**
 * What to tell a person after enriching in one click: how much was filled and from where, what
 * was left alone because the item holds something different, or why nothing was certain.
 */
export function enrichSummary(
	result: EnrichNowResponse,
	sources: ItemSourceResponse[]
): { title: string; description?: string } {
	const left = result.skipped.length
		? `${plural(result.skipped.length, 'field differs', 'fields differ')} and ${
				result.skipped.length === 1 ? 'was' : 'were'
			} left alone.`
		: undefined;
	if (result.outcome === 'filled') {
		const names = Object.entries(result.filled_by)
			.filter(([, count]) => count > 0)
			.sort((a, b) => b[1] - a[1])
			.map(
				([provider]) => sources.find((s) => s.provider === provider)?.provider_label ?? provider
			);
		return {
			title: `Filled ${plural(result.applied.length, 'field', 'fields')} from ${listed(names)}`,
			description: left
		};
	}
	if (result.outcome === 'nothing_to_fill') {
		return { title: 'Nothing new to fill in', description: left };
	}
	const why = Object.values(result.review).join(' ');
	return { title: "Couldn't be sure of a match", description: why || undefined };
}

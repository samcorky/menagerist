import type {
	CandidateResponse,
	CombinedReviewResponse,
	EnrichNowResponse,
	ItemSourceLinkResponse,
	ItemSourceResponse,
	LookupRecordResponse
} from '$lib/api/client';
import { formatDay } from '$lib/format-date';

// What the item page shows for the outside sources its type is enriched from: for each, whether
// the item is matched to a record there, and the words for the buttons.

/** How many records one page of a search for an item holds; "Show more" reads the next. */
export const SEARCH_PAGE = 10;

/** A record a search for an item found, and how many of the person's other items it matches. */
export type FoundForItem = { record: CandidateResponse; otherItems: number };

/**
 * The records a search of a source for `itemId` found. Two copies of one book are fine, but an
 * accidental duplicate is worth a flag, so each counts the other items already matched to it.
 */
export function foundFor(itemId: string, records: LookupRecordResponse[]): FoundForItem[] {
	return records.map((record) => ({
		record,
		otherItems: record.item_ids.filter((id) => id !== itemId).length
	}));
}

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

/** The fields that still hold what a source gave, each with its key to take it back by. */
export function gaveFields(source: ItemSourceResponse): { key: string; name: string }[] {
	return source.gave.flatMap((name, at) => {
		const key = source.gave_keys[at];
		return key === undefined ? [] : [{ key, name }];
	});
}

/** Whether there are matches at two sources or more, to compare side by side. */
export function canCombine(sources: ItemSourceResponse[]): boolean {
	return sources.filter(linkedTo).length > 1;
}

export type SourceStep = { action: 'enrich' | 'fill' | 'look'; line: string };

/**
 * An item's source actions in the order it needs them, each with a line saying what it does. With
 * nothing linked, looking for a match leads: Enrich can then only link by an id the item holds.
 */
export function sourceSteps({
	linked,
	combine,
	unlinked
}: {
	/** Whether the item is linked at any source. */
	linked: boolean;
	/** Whether it is linked at two or more, to fill in from side by side. */
	combine: boolean;
	/** Whether a source is still without a link. */
	unlinked: boolean;
}): SourceStep[] {
	if (!linked)
		return [
			{ action: 'look', line: 'Search your sources by name' },
			{
				action: 'enrich',
				line: 'Links where an id the item holds, such as an ISBN, settles it, then fills empty fields'
			}
		];
	const steps: SourceStep[] = [
		{ action: 'enrich', line: 'Fills empty fields from your linked sources' }
	];
	if (combine) steps.push({ action: 'fill', line: 'Choose each field from every linked source' });
	if (unlinked) steps.push({ action: 'look', line: 'Search your other sources by name' });
	return steps;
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
	return sources.map((s) =>
		s.provider === provider ? { ...s, link: null, gave: [], gave_keys: [] } : s
	);
}

/**
 * A kind's name as it reads mid-sentence: "films", "TV series". It starts with a capital,
 * which a sentence drops, unless the name starts with an acronym.
 */
export function inSentence(kindLabel: string): string {
	const acronym = /^[A-Z]{2}/.test(kindLabel);
	return acronym ? kindLabel : kindLabel.charAt(0).toLowerCase() + kindLabel.slice(1);
}

/** The label of the search box: "Search films", "Search TV series". */
export function searchLabel(kindLabel: string): string {
	return `Search ${inSentence(kindLabel)}`;
}

/** The text a search starts from: the item's name, so a first look needs no typing. */
export function searchStart(name: string): string {
	return name.trim();
}

/**
 * What the search box holds when it is not a name to look for: a pasted ISBN or barcode, or the
 * address of a record at the source. The dialog says so ("Looking up ISBN 978…"), so a person sees
 * their paste was understood. Null for ordinary words.
 */
export function recognised(
	text: string,
	source: { provider_label: string; website?: string | null }
): string | null {
	const typed = text.trim();
	const digits = typed.replace(/[\s-]/g, '');
	if (/^(?:97[89])?\d{9}[\dXx]$/.test(digits) && (digits.length === 10 || digits.length === 13)) {
		return `ISBN ${digits}`;
	}
	if (/^\d{8,14}$/.test(digits)) return `barcode ${digits}`;
	if (/^https?:\/\//i.test(typed) && source.website) {
		const host = (address: string) => {
			try {
				return new URL(address).hostname.replace(/^www\./, '');
			} catch {
				return null;
			}
		};
		const wanted = host(source.website);
		if (wanted && host(typed) === wanted) return `a link from ${source.provider_label}`;
	}
	return null;
}

/** The buttons a source shows for an item, in order: what it can do now. */
export function actionsFor(
	source: ItemSourceResponse
): ('link' | 'enrich' | 'related' | 'unlink')[] {
	return linkedTo(source) ? ['enrich', 'related', 'unlink'] : ['enrich', 'link'];
}

/** The name of the action that offers what a source links to the item's record. */
export function relatedLabel(source: ItemSourceResponse): string {
	return `Connect what ${source.provider_label} links to this`;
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

/** The labels of sources by their keys, as a list a person reads. */
function labelled(providers: string[], sources: ItemSourceResponse[]): string {
	return listed(providers.map((p) => sources.find((s) => s.provider === p)?.provider_label ?? p));
}

/**
 * What to tell a person after enriching in one click: which sources it matched, how much was
 * filled and from where, what was left alone because the item holds something different, or why
 * nothing was certain.
 */
export function enrichSummary(
	result: EnrichNowResponse,
	sources: ItemSourceResponse[]
): { title: string; description?: string } {
	const joined = (...parts: (string | undefined)[]) => parts.filter(Boolean).join(' ') || undefined;
	const matched = result.linked.length
		? `Linked to ${labelled(result.linked, sources)}.`
		: undefined;
	const left = result.skipped.length
		? `${plural(result.skipped.length, 'field differs', 'fields differ')} and ${
				result.skipped.length === 1 ? 'was' : 'were'
			} left alone.`
		: undefined;
	const why = Object.values(result.review).join(' ') || undefined;
	const kept = result.pictures > 0 ? 'A picture was kept as the cover.' : undefined;
	if (result.outcome === 'filled') {
		if (result.applied.length === 0) {
			return { title: 'Kept a picture as the cover', description: joined(matched, left, why) };
		}
		const names = Object.entries(result.filled_by)
			.filter(([, count]) => count > 0)
			.sort((a, b) => b[1] - a[1])
			.map(([provider]) => provider);
		return {
			title: `Filled ${plural(result.applied.length, 'field', 'fields')} from ${labelled(names, sources)}`,
			description: joined(matched, kept, left, why)
		};
	}
	if (result.outcome === 'nothing_to_fill') {
		return result.linked.length
			? {
					title: `Linked to ${labelled(result.linked, sources)}`,
					description: joined('Nothing new to fill in.', left, why)
				}
			: { title: 'Nothing new to fill in', description: joined(left, why) };
	}
	return { title: "Couldn't be sure of a match", description: why };
}

/** How many fields the sources could fill in or bring up to date, as the review ticks them. */
export function fieldsToUpdate(review: CombinedReviewResponse): number {
	return review.rows.filter(
		(row) => row.ticked && (row.status === 'new' || row.status === 'source_changed')
	).length;
}

/** What the card says when the sources have something for the item. */
export function updateLine(count: number): string | null {
	if (count < 1) return null;
	return `Your sources have something to add to ${count === 1 ? '1 field' : `${count} fields`}.`;
}

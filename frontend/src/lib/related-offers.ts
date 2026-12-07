import type { LookupRecordResponse } from '$lib/api/client';
import { soleItem } from '$lib/record-connect';

// What a source links to an item's record (its cast, its authors, an album's artist), offered to
// be connected to the item (#368). Nothing here knows what the records are: a record is one of the
// person's items or it is not, and the person chooses what to connect or create.

/** How many of a group are listed before the rest are asked for; a cast can run to hundreds. */
export const MOST_SHOWN = 20;

/**
 * What can be done with a linked record: it is `connected` to the item already, it is `yours`
 * (exactly one of the person's items, so it can be connected), it is `missing` (none of theirs, so
 * it could be created), or it is `unclear` (two or more copies, so the person connects it from
 * its own page).
 */
export type OfferState = 'connected' | 'yours' | 'missing' | 'unclear';

export type Offer = { record: LookupRecordResponse; state: OfferState; itemId: string | null };

/** Each record of a group with what can be done with it, given what the item is connected to. */
export function offersFor(
	records: readonly LookupRecordResponse[],
	own: string,
	connected: ReadonlySet<string>
): Offer[] {
	return records.map((record) => {
		const sole = soleItem(record.item_ids);
		if (record.item_ids.length === 0) return { record, state: 'missing', itemId: null };
		if (sole === null) return { record, state: 'unclear', itemId: null };
		if (sole === own || connected.has(sole)) return { record, state: 'connected', itemId: sole };
		return { record, state: 'yours', itemId: sole };
	});
}

/** The records ticked to start with: the ones that are yours, never the ones to be created. */
export function startingTicks(offers: readonly Offer[]): Set<string> {
	return new Set(
		offers.filter((offer) => offer.state === 'yours').map((offer) => offer.record.external_id)
	);
}

/** What the done toast says, from how many were connected and how many created. */
export function doneSummary(connected: number, created: number): string {
	const people = (count: number) => (count === 1 ? '1 record' : `${count} records`);
	if (created > 0) return `Created ${people(created)} and connected ${people(connected)}`;
	return `Connected ${people(connected)}`;
}

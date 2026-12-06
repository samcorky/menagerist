import type { RelatedGroupResponse } from '$lib/api/client';

// A source record's page (#1009): what its source links to it, which of those are the person's,
// and a filter to show only what is missing or only what is theirs.

export type RecordFilter = 'all' | 'missing' | 'yours';

const FILTERS: readonly RecordFilter[] = ['all', 'missing', 'yours'];

/** The filter the address asks for (`?show=missing`); all when it asks for none it knows. */
export function chosenFilter(value: string | null): RecordFilter {
	return FILTERS.find((filter) => filter === value) ?? 'all';
}

/** The address's query for a filter; all needs none. */
export const recordQuery = (filter: RecordFilter) => (filter === 'all' ? '' : `?show=${filter}`);

type Linked = Pick<RelatedGroupResponse, 'records'>;

type Held = { item_ids: readonly string[]; edition_item_ids: readonly string[] };

// A book you have in another edition is yours for counting: you have the book. It is never
// matched to this edition, which can still be added as an item of its own (#1036).
const yours = (record: Held) => record.item_ids.length > 0 || record.edition_item_ids.length > 0;

/** The item holding another edition of a record, when no item holds this one. */
export function editionOf(record: Held): string | null {
	if (record.item_ids.length > 0) return null;
	return record.edition_item_ids[0] ?? null;
}

/** How many linked records each filter shows, for its chip. */
export function filterCounts(groups: readonly Linked[]): Record<RecordFilter, number> {
	const records = groups.flatMap((group) => group.records);
	const mine = records.filter(yours).length;
	return { all: records.length, missing: records.length - mine, yours: mine };
}

/** The groups with only the records the filter shows; a group left with none is dropped. */
export function shownGroups<G extends Linked>(groups: readonly G[], filter: RecordFilter): G[] {
	if (filter === 'all') return [...groups];
	const keep = filter === 'yours' ? yours : (record: G['records'][number]) => !yours(record);
	return groups
		.map((group) => ({ ...group, records: group.records.filter(keep) }))
		.filter((group) => group.records.length > 0);
}

/** How many of a group the person has, as a line under its heading. */
export function haveLine(group: Linked): string {
	const total = group.records.length;
	const mine = group.records.filter(yours).length;
	if (total === 1) return mine ? 'You have it' : "You don't have it";
	if (mine === 0) return 'You have none of these';
	if (mine === total) return `You have all ${total}`;
	return `You have ${mine} of ${total}`;
}

/** How many records of a group show before the rest are asked for. */
export const GROUP_SHOWN = 20;

/** The records of a group to draw: all of them once opened, otherwise the first few. */
export function visibleRecords<R>(records: readonly R[], opened: boolean): R[] {
	return opened ? [...records] : records.slice(0, GROUP_SHOWN);
}

/** The button's words for a group with more than it shows, or null when it shows all. */
export function showAllLabel(total: number, opened: boolean): string | null {
	return opened || total <= GROUP_SHOWN ? null : `Show all ${total}`;
}

/** A line saying a group is cut short, when the source has more than it listed. */
export function cutNote(listed: number, total: number | null | undefined): string | null {
	return total != null && total > listed ? `Showing the first ${listed} of ${total}.` : null;
}

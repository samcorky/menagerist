import type {
	ApplyComparisonRequest,
	CombinedReviewResponse,
	CombinedRowResponse,
	NewChoiceRequest,
	NewFieldRequest,
	SourceStateResponse
} from '$lib/api/client';

// The review of all of an item's sources side by side: each item field with what every source
// offers, a tick, and where they differ, whose value to take. The server compares them; this is
// only what the person has ticked and picked, and the words for it.

export type CombinedChoices = {
	/** Whether each item field is ticked, by field. */
	ticks: Record<string, boolean>;
	/** The source whose value each field takes; null for a list, which takes the merged one. */
	picks: Record<string, string | null>;
};

const isList = (row: CombinedRowResponse) => Array.isArray(row.proposed);

const offeredBy = (row: CombinedRowResponse, provider: string | null | undefined) =>
	row.offers.some((offer) => offer.provider === provider);

/**
 * What is ticked and picked for a review the server has just sent. A field the person touched
 * keeps their tick, and their pick while that source still offers it.
 */
export function choicesFor(
	review: CombinedReviewResponse,
	touched: ReadonlySet<string>,
	before: CombinedChoices
): CombinedChoices {
	const ticks: Record<string, boolean> = {};
	const picks: Record<string, string | null> = {};
	for (const row of review.rows) {
		const field = row.target;
		const kept = touched.has(field);
		ticks[field] = kept ? before.ticks[field] === true : row.ticked;
		const fallback = isList(row) ? null : (row.chosen_from[0] ?? row.offers[0].provider);
		picks[field] =
			kept && !isList(row) && offeredBy(row, before.picks[field]) ? before.picks[field] : fallback;
	}
	return { ticks, picks };
}

/** What would be written for a field, given the source picked. */
export function shownValue(row: CombinedRowResponse, pick: string | null): unknown {
	const offer = row.offers.find((o) => o.provider === pick);
	return offer ? offer.value : row.proposed;
}

export function tickedCount(
	review: CombinedReviewResponse,
	ticks: Record<string, boolean>
): number {
	return review.rows.filter((row) => ticks[row.target]).length;
}

export function applyComparisonBody(
	review: CombinedReviewResponse,
	choices: CombinedChoices,
	records: Record<string, string>,
	mappings: Record<string, Record<string, string>>,
	newFields: NewFieldRequest[] = [],
	newChoices: NewChoiceRequest[] = []
): ApplyComparisonRequest {
	const fields = review.rows
		.filter((row) => choices.ticks[row.target])
		.map((row) => {
			const provider = choices.picks[row.target];
			return provider ? { target: row.target, provider } : { target: row.target };
		});
	return {
		version: review.version,
		fields,
		records,
		mappings,
		...(newFields.length > 0 && { new_fields: newFields }),
		...(newChoices.length > 0 && { new_choices: newChoices })
	};
}

/** The fields with something to decide, and those the item already has as the sources say. */
export function splitRows(rows: CombinedRowResponse[]): {
	open: CombinedRowResponse[];
	settled: CombinedRowResponse[];
} {
	return {
		open: rows.filter((row) => row.status !== 'same'),
		settled: rows.filter((row) => row.status === 'same')
	};
}

/** Tick every field the item has nothing in; the others stay as they were. */
export function tickAllEmpty(
	review: CombinedReviewResponse,
	ticks: Record<string, boolean>
): Record<string, boolean> {
	const next = { ...ticks };
	for (const row of review.rows) {
		if (row.status === 'new') next[row.target] = true;
	}
	return next;
}

const joined = (names: string[]) =>
	names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;

/** How the sources stand on a field, with their names. */
export function outcomeWords(row: CombinedRowResponse, labels: Record<string, string>): string {
	const name = (provider: string) => labels[provider] ?? provider;
	switch (row.outcome) {
		case 'differ':
			return 'Sources differ';
		case 'agree':
			return 'Sources agree';
		case 'merged':
			return row.chosen_from.length
				? `Merged from ${joined(row.chosen_from.map(name))}`
				: 'Nothing to add';
		default:
			return `Only ${name(row.offers[0].provider)}`;
	}
}

/** Why a source takes no part in the review, or null for one that was read. */
export function sourceNote(state: SourceStateResponse): string | null {
	switch (state.status) {
		case 'read':
			return null;
		case 'not_matched':
			return `${state.label}: not linked to a record`;
		case 'off':
			return `${state.label}: turned off`;
		case 'not_kept':
			return `${state.label}: its terms do not let values be kept`;
		default:
			return `${state.label}: ${state.message ?? 'could not be read'}`;
	}
}

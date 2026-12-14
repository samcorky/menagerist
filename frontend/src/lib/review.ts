import { formatDuration } from '$lib/field-types/duration/format';
import { locationText } from '$lib/field-types/location/format';
import { placesBody, type PlaceChoices } from '$lib/place-choices';
import type {
	ApplyReviewRequest,
	FieldStatus,
	NewChoiceRequest,
	NewFieldRequest,
	ReviewResponse,
	ReviewRowResponse
} from '$lib/api/client';

// The review of an enrichment: each field of a record from a source next to what the item
// holds, a tick for each, and a choice of where it goes. The server works out the values and
// statuses; this is only what the person has ticked and chosen, and the words for it.

export type Choices = {
	/** Whether each source field is ticked, by source field. */
	ticks: Record<string, boolean>;
	/** The item field each source field goes to, as the server settled it. */
	targets: Record<string, string>;
};

/** Whether a row has somewhere to go and something to write there. */
export function canUse(row: ReviewRowResponse): boolean {
	// A place still to be looked up has its field, and nothing to put in it.
	return row.target !== null && !row.needs_lookup;
}

/**
 * What is ticked for a review the server has just sent. A field the person touched keeps their
 * tick (unless it now goes nowhere); the rest take the server's own default.
 */
export function choicesFor(
	review: ReviewResponse,
	touched: ReadonlySet<string>,
	before: Choices
): Choices {
	const ticks: Record<string, boolean> = {};
	const targets: Record<string, string> = {};
	for (const row of review.rows) {
		const field = row.source_field;
		const hasTarget = canUse(row);
		ticks[field] = hasTarget && (touched.has(field) ? before.ticks[field] === true : row.ticked);
		if (row.target !== null) targets[field] = row.target;
	}
	return { ticks, targets };
}

/** Record that the person sent a source field to another item field. */
export function redirect(
	redirected: Record<string, string>,
	sourceField: string,
	target: string
): Record<string, string> {
	return { ...redirected, [sourceField]: target };
}

/** Tick every field the item has nothing in; the others stay as they were. */
export function acceptAllEmpty(
	review: ReviewResponse,
	ticks: Record<string, boolean>
): Record<string, boolean> {
	const next = { ...ticks };
	for (const row of review.rows) {
		if (row.target !== null && row.status === 'new') next[row.source_field] = true;
	}
	return next;
}

/** How many fields applying would write. */
export function summary(review: ReviewResponse, ticks: Record<string, boolean>): number {
	return review.rows.filter((row) => canUse(row) && ticks[row.source_field]).length;
}

export function canApply(review: ReviewResponse, ticks: Record<string, boolean>): boolean {
	return review.can_apply && summary(review, ticks) > 0;
}

/** The request that writes the ticked fields, and remembers where every field goes. */
export function applyBody(
	review: ReviewResponse,
	ticks: Record<string, boolean>,
	provider: string,
	newFields: NewFieldRequest[] = [],
	newChoices: NewChoiceRequest[] = [],
	places: PlaceChoices = {}
): ApplyReviewRequest {
	const fields = review.rows
		.filter((row) => canUse(row) && ticks[row.source_field])
		.map((row) => ({ source_field: row.source_field, target: row.target as string }));
	const mapping: Record<string, string> = {};
	for (const row of review.rows) {
		if (row.target !== null) mapping[row.source_field] = row.target;
	}
	return {
		provider,
		external_id: review.external_id,
		version: review.version,
		fields,
		mapping,
		...(newFields.length > 0 && { new_fields: newFields }),
		...(newChoices.length > 0 && { new_choices: newChoices }),
		...(Object.keys(places).length > 0 && { places: placesBody(places) })
	};
}

const STATUS_WORDS: Record<FieldStatus, string> = {
	new: 'Nothing there yet',
	same: 'Already the same',
	source_changed: 'The source has a newer value',
	item_edited: 'You changed this',
	conflict: 'You and the source both changed this'
};

/** A status in the words a collector would use; a field with no status has nowhere to go. */
export function statusWords(status: FieldStatus | null): string {
	return status === null ? 'No field fits yet' : STATUS_WORDS[status];
}

/** A row of a list, such as a track, as one line: "A1. So What (8:56)". */
function rowText(row: Record<string, unknown>): string {
	const { position, title, duration } = row;
	const length = typeof duration === 'number' ? formatDuration(duration) : duration;
	return `${position ? `${position}. ` : ''}${title}${length ? ` (${length})` : ''}`;
}

const isRow = (value: unknown): value is Record<string, unknown> =>
	typeof value === 'object' && value !== null && 'title' in value;

/** A value as text a person can read; nothing, an empty list and blank text are all empty. */
export function valueText(value: unknown): string {
	if (value === null || value === undefined) return '';
	if (typeof value === 'string') return value;
	if (typeof value === 'boolean') return value ? 'Yes' : 'No';
	if (typeof value === 'number') return String(value);
	if (Array.isArray(value)) {
		// Rows read as a list, one to a line.
		return value
			.map(valueText)
			.filter(Boolean)
			.join(value.some(isRow) ? '\n' : ', ');
	}
	if (isRow(value)) return rowText(value);
	return locationText(value) || JSON.stringify(value);
}

/** A source's field name as a label: `page_count` reads "Page count". */
export function sourceFieldName(sourceField: string): string {
	const spaced = sourceField.replace(/_+/g, ' ').trim();
	return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/**
 * What to say about a row. New tags are added to the ones the item already has, so a
 * `new` tags row is not "nothing there yet".
 */
export function rowStatusWords(row: ReviewRowResponse): string {
	if (row.target !== null && row.needs_lookup) return 'Find it on the map to use it';
	if (row.target === 'tags' && row.status === 'new') return 'Adds to the tags';
	return statusWords(row.status);
}

/**
 * Why a field was put where it is, when that is not the obvious same name: a choice kept for
 * the type, or a similar name. Said so a surprising choice can be understood and changed.
 */
export function basisWords(row: ReviewRowResponse, fields: Record<string, string>): string | null {
	if (row.target === null) return null;
	if (row.basis === 'chosen') return 'Your saved choice';
	if (row.basis === 'similar_name') return `Similar name: ${fields[row.target] ?? row.target}`;
	return null;
}

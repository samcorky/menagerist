import { formatDuration } from '$lib/field-types/duration/format';
import { locationText } from '$lib/field-types/location/format';
import type { Basis, FieldStatus } from '$lib/api/client';

// The words for what a source offers an item: how each field stands, and its values as text.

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

/** Why a source field goes where it does, when that needs saying; the same name does not. */
export function basisWords(
	target: string | null,
	basis: Basis | null | undefined,
	fields: Record<string, string>
): string | null {
	if (target === null) return null;
	if (basis === 'chosen') return 'Your saved choice';
	if (basis === 'similar_name') return `Similar name: ${fields[target] ?? target}`;
	return null;
}

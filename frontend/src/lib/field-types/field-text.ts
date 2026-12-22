import type { JsonSchemaProperty } from '$lib/json-schema';
import { coreForProp } from './core';

/** A plain value as text: a word, a number, or a list of them; null for anything else. */
function plainText(value: unknown): string | null {
	if (typeof value === 'string') return value;
	if (typeof value === 'number' || typeof value === 'boolean') return String(value);
	if (Array.isArray(value)) {
		const parts = value.map(plainText);
		return parts.length > 0 && parts.every((part) => part !== null) ? parts.join(', ') : null;
	}
	return null;
}

/**
 * A field's value as short plain text ("£3.50", "4 stars", "CD, Tape", "1:02:03"), or null when
 * there is nothing to say. A kind words its own value with `formatText`; any other value that is
 * only words, numbers or a list of them is written as it is. Cards, the quick text of a query,
 * item history and anything else that needs a value as a line should come here, not format it
 * again.
 */
export function fieldText(prop: JsonSchemaProperty, value: unknown): string | null {
	const own = coreForProp(prop)?.formatText?.(value, prop);
	const text = typeof own === 'string' ? own : own === null ? null : plainText(value);
	return text === null || text === '' ? null : text;
}

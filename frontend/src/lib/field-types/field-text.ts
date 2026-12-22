import type { ComputedValueResponse } from '$lib/api/client';
import type { JsonSchemaProperty } from '$lib/json-schema';
import type { EditorField } from '$lib/schema-types';
import { coreForProp } from './core';
import { propertyFromField } from './registry';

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

/**
 * What the server worked out for a computed field, as short plain text, or null when it gave
 * no value. The kinds a value comes in are named as the field kinds that word them.
 */
export function computedText(computed: ComputedValueResponse): string | null {
	if (computed.value === null || computed.value === undefined) return null;
	const shown =
		computed.type === 'money'
			? { value: computed.value, currency: computed.currency }
			: computed.value;
	const prop = propertyFromField({
		key: 'worked-out',
		label: 'Worked out',
		kind: computed.type as EditorField['kind'],
		required: false,
		options: [],
		subFields: []
	});
	return fieldText(prop, shown);
}

import type { NewFieldRequest } from '$lib/api/client';
import { generateFieldKey } from '$lib/field-key';

// Adding a field to one item from a review, for a value with nowhere to go. The server checks
// the field and adds it with the value on apply.

/** The choice in a "goes to" list that asks for a new field; no field key can look like it. */
export const ADD_FIELD = ':new';

export type NewFieldKind = NewFieldRequest['kind'];

export function newField(label: string, kind: NewFieldKind, taken: string[]): NewFieldRequest {
	const name = label.trim();
	return { key: generateFieldKey(name, taken), label: name, kind };
}

/** A field's name in a list of places, saying when only this item has it. */
export function fieldName(key: string, fields: Record<string, string>, own: string[]): string {
	const name = fields[key] ?? key;
	return own.includes(key) ? `${name} (this item)` : name;
}

/** The choices of target, by source, without those that sent something to `key`. */
export function pointingElsewhere(
	mappings: Record<string, Record<string, string>>,
	key: string
): Record<string, Record<string, string>> {
	return Object.fromEntries(
		Object.entries(mappings).map(([provider, chosen]) => [
			provider,
			Object.fromEntries(Object.entries(chosen).filter(([, target]) => target !== key))
		])
	);
}

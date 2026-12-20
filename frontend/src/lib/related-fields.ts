import { coreForProp } from '$lib/field-types/core';
import { readPropMeta } from '$lib/prop-meta';
import type { JsonSchemaProperty } from '$lib/json-schema';
import { typeOfKind, type ReadableField } from '$lib/expression';

type Typed = {
	label: string;
	attributes_schema?: unknown;
	effective_schema?: unknown;
};

const READABLE = new Set(['number', 'date']);

function fieldsOf(schema: unknown): { key: string; label: string; type: 'number' | 'date' }[] {
	const props = (schema as { properties?: Record<string, JsonSchemaProperty> } | null)?.properties;
	if (!props || typeof props !== 'object') return [];
	const found: { key: string; label: string; type: 'number' | 'date' }[] = [];
	for (const [key, prop] of Object.entries(props)) {
		if (readPropMeta(prop).archived === true) continue;
		const kind = coreForProp(prop)?.kind;
		// A worked-out field stores no value to read.
		const type = kind && kind !== 'computed' ? typeOfKind(kind) : null;
		if (type && READABLE.has(type)) {
			found.push({
				key,
				label: typeof prop.title === 'string' ? prop.title : key,
				type: type as 'number' | 'date'
			});
		}
	}
	return found;
}

function gather(types: readonly Typed[], on: 'item' | 'connection'): ReadableField[] {
	const byKey = new Map<
		string,
		{ key: string; label: string; type: 'number' | 'date'; from: string[] }
	>();
	for (const t of types) {
		for (const f of fieldsOf(t.effective_schema ?? t.attributes_schema)) {
			const same = byKey.get(`${f.key}|${f.type}`);
			if (same) same.from.push(t.label);
			else byKey.set(`${f.key}|${f.type}`, { ...f, from: [t.label] });
		}
	}
	return [...byKey.values()].map((f) => ({
		key: f.key,
		label: `${f.label} (${f.from.join(', ')})`,
		on,
		type: f.type
	}));
}

/**
 * The number and date fields a formula can read off the items at the far end of a connection:
 * those of every item type, once per key and kind, with the types that have it in brackets.
 */
export const itemFields = (types: readonly Typed[]): ReadableField[] => gather(types, 'item');

/** The same for the connection types themselves, which hold fields of their own. */
export const connectionFields = (types: readonly Typed[]): ReadableField[] =>
	gather(types, 'connection');

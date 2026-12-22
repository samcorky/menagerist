import { foldText } from '$lib/fold-text';
import { descriptorForProp } from '$lib/field-types';
import { readPropMeta } from '$lib/schema-meta';
import type { AttributesSchema, JsonSchemaProperty } from '$lib/schema-types';

export type MatchContext = {
	label: string;
	text: string;
	/** The whole line to show, when it is not "Matched in label: text". */
	line?: string;
};

/** The fewest characters of search text the server matches loosely (a typo of a name). */
const MIN_CLOSE_LENGTH = 4;

/** Every string and number inside a value (never keys, booleans or nulls), in order. */
function scalars(value: unknown): string[] {
	if (typeof value === 'string') return [value];
	if (typeof value === 'number') return [String(value)];
	if (Array.isArray(value)) return value.flatMap(scalars);
	if (typeof value === 'object' && value !== null) return Object.values(value).flatMap(scalars);
	return [];
}

/** Mirrors the server: archived, opted-out and non-searchable fields are never searched. */
function isSearchable(prop: JsonSchemaProperty): boolean {
	const meta = readPropMeta(prop);
	if (meta.archived === true || meta.search === false) return false;
	return descriptorForProp(prop)?.searchable !== false;
}

/**
 * Why an item matched a search, when the reason is not its name or description: the label of the
 * first field whose value contains the text, and that value (the cell text for a table).
 * Returns null when the name or description matched, or nothing visible did.
 */
export function matchContext(
	item: { name: string; description?: string | null; attributes?: Record<string, unknown> | null },
	schema: AttributesSchema | null | undefined,
	q: string
): MatchContext | null {
	const needle = foldText(q.trim());
	if (!needle) return null;
	if (foldText(item.name).includes(needle)) return null;
	if (foldText(item.description ?? '').includes(needle)) return null;

	const attributes = item.attributes ?? {};
	const properties = schema?.properties ?? {};
	const known = Object.keys(properties).filter((key) => key in attributes);
	const unknown = Object.keys(attributes).filter((key) => !Object.hasOwn(properties, key));
	for (const key of [...known, ...unknown]) {
		const prop = Object.hasOwn(properties, key) ? properties[key] : undefined;
		if (prop && !isSearchable(prop)) continue;
		const text = scalars(attributes[key]).find((s) => foldText(s).includes(needle));
		if (text !== undefined) return { label: prop?.title || key, text };
	}
	return null;
}

/**
 * Why an item came up for `q` when nothing in it holds the text, but a name is close to it, as
 * in "hobit" for "The Hobbit". The server found it, so by elimination (no name, description, field
 * value or connection holds the text) that is why.
 */
export function closeMatch(
	item: { name: string; description?: string | null },
	q: string
): MatchContext | null {
	const text = q.trim();
	const needle = foldText(text);
	if (text.length < MIN_CLOSE_LENGTH) return null;
	if (foldText(item.name).includes(needle)) return null;
	if (foldText(item.description ?? '').includes(needle)) return null;
	return { label: 'Close match', text, line: `Close match for “${text}”` };
}

/** Why an item was found by text on a connection: the item at its other end, and the text. */
export function connectionMatch(hit: {
	via_item?: string | null;
	via_text?: string | null;
}): MatchContext | null {
	return connectionMatchOf(
		hit.via_item && hit.via_text ? { item: hit.via_item, text: hit.via_text } : null
	);
}

/** The same, from a listed item's `matched_connection`. */
export function connectionMatchOf(
	match: { item: string; text: string } | null | undefined
): MatchContext | null {
	return match ? { label: `Connection to ${match.item}`, text: match.text } : null;
}

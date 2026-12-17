import type { EdgeTypeResponse } from '$lib/api/client';
import { readHighlights } from '$lib/schema-meta';

// What a source says about a record's link (the part played, the job done) kept on the connection
// made from it (#1185). Nothing here knows what the detail means: it goes into one of the
// connection type's own plain text fields, chosen by the person when there is more than one.

export type TextField = { key: string; title: string };

/** The plain text fields a connection type defines: not numbers, dates or fixed choices. */
export function textFields(type: Pick<EdgeTypeResponse, 'attributes_schema'>): TextField[] {
	const properties = (type.attributes_schema as { properties?: Record<string, unknown> } | null)
		?.properties;
	return Object.entries(properties ?? {}).flatMap(([key, value]) => {
		const field = value as { type?: unknown; format?: unknown; enum?: unknown; title?: unknown };
		if (field.type !== 'string' || field.format || field.enum) return [];
		return [{ key, title: typeof field.title === 'string' && field.title ? field.title : key }];
	});
}

/**
 * The field the detail goes into: the one the person chose if it is still there, else the one
 * the connection type remembers for this source, else the only text field. With several and no
 * choice it is not guessed, so the person is asked.
 */
export function detailField(
	fields: readonly TextField[],
	chosen: string | undefined,
	saved: string | null = null
): string | null {
	const picked =
		fields.find((field) => field.key === chosen) ?? fields.find((f) => f.key === saved);
	if (picked) return picked.key;
	return fields.length === 1 ? fields[0].key : null;
}

/** The value for each item's connection, under `field`; an item listed twice keeps both details. */
export function detailValues(
	entries: readonly { itemId: string; detail: string | null | undefined }[],
	field: string
): Record<string, Record<string, string>> {
	const lines = new Map<string, string[]>();
	for (const { itemId, detail } of entries) {
		const line = detail?.trim();
		if (!line) continue;
		const seen = lines.get(itemId) ?? [];
		if (!seen.includes(line)) seen.push(line);
		lines.set(itemId, seen);
	}
	return Object.fromEntries(
		[...lines].map(([itemId, seen]) => [itemId, { [field]: seen.join(', ') }])
	);
}

/** Whether the connection type shows `field` on a connection's card, as its own highlights say. */
export function shownOnConnection(
	type: Pick<EdgeTypeResponse, 'attributes_schema'>,
	field: string
): boolean {
	return readHighlights(type.attributes_schema, 'connection').some((entry) => entry.key === field);
}

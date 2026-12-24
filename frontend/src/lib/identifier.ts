/**
 * Fields an item type marks as identifying its items (an ISBN, a catalogue number, a serial),
 * and the check for another item holding the same value. Like the name check, it only warns.
 */
import { listNodes, type NodeResponse } from '$lib/api/client';
import { foldText } from '$lib/fold-text';
import { isSection, schemaToItems } from '$lib/schema-editor-items';
import type { AttributesSchema, EditorField } from '$lib/schema-types';

export type IdentifyingField = { key: string; label: string };

/** How many items the search reads: enough that the exact value is among them. */
const READ = 50;

function textFields(schema: AttributesSchema | null): EditorField[] {
	return schemaToItems(schema)
		.flatMap((item) => (isSection(item) ? item.fields : [item]))
		.filter((field) => field.kind === 'text' && !field.meta?.archived);
}

/** The type's single-line text fields marked as identifying its items, in display order. */
export function identifyingFields(schema: AttributesSchema | null): IdentifyingField[] {
	return textFields(schema)
		.filter((field) => field.meta?.identifies === true)
		.map(({ key, label }) => ({ key, label }));
}

/**
 * The field to suggest marking as identifying: the first one that takes barcodes, when the type
 * marks none as identifying. Null when the type already has one, or has no barcode field.
 */
export function suggestIdentifier(fields: readonly EditorField[]): EditorField | null {
	const text = fields.filter((field) => field.kind === 'text' && !field.meta?.archived);
	if (text.some((field) => field.meta?.identifies === true)) return null;
	return text.find((field) => field.meta?.barcode === true) ?? null;
}

const same = (a: string, b: string) => foldText(a.trim()) === foldText(b.trim());

/** Another item of this type holding exactly `value` in field `key`, or null. Ignores case. */
export async function findByIdentifier(
	type: string,
	key: string,
	value: string,
	except?: string
): Promise<NodeResponse | null> {
	const wanted = value.trim();
	if (!type || !wanted) return null;
	const result = await listNodes({ query: { type, q: wanted, limit: READ } });
	return (
		(result.data ?? []).find((item) => {
			const held = item.attributes?.[key];
			return item.id !== except && typeof held === 'string' && same(held, wanted);
		}) ?? null
	);
}

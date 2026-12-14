import { readPropMeta } from '$lib/schema-meta';
import type { AttributesSchema, JsonSchemaProperty } from '$lib/schema-types';

/** A table row's cells; a quantity column's cell is its own nested `{value, unit}`-shaped row. */
export type GroupRow = Record<string, string | Record<string, string>>;

/** A checklist's stored row: free text plus its own persisted tick. */
export type ChecklistRow = { text: string; done: boolean };

/** How a detail that the type's fields do not define is edited and stored. */
export type DetailKind = 'text' | 'number' | 'boolean' | 'json';

export type AttributeRow = {
	key: string;
	value: string | GroupRow[] | GroupRow | string[] | ChecklistRow[];
	/** Type of a value under a key no schema defines; text when unset. Ignored for defined fields. */
	kind?: DetailKind;
	/** The stored value of a row the form cannot edit; written back unchanged. */
	raw?: unknown;
};

function isGroupValue(value: unknown): value is Record<string, unknown>[] {
	return (
		Array.isArray(value) &&
		value.every((v) => typeof v === 'object' && v !== null && !Array.isArray(v))
	);
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** A table cell's value as edited text; a quantity cell keeps its own nested shape. */
// A location's outline is nested lists, which the form holds as JSON to give back unchanged.
const OUTLINE = 'area';
const partText = (key: string, value: unknown) =>
	key === OUTLINE ? JSON.stringify(value) : String(value);

function stringifyCell(value: unknown): string | Record<string, string> {
	if (isPlainObject(value)) {
		return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, partText(k, v)]));
	}
	return String(value);
}

function compareKeys(a: string, b: string): number {
	const lower = a.toLowerCase().localeCompare(b.toLowerCase());
	return lower !== 0 ? lower : a.localeCompare(b);
}

/**
 * Convert an API `attributes` dict into editable rows, ordered by name (case-insensitively):
 * the database does not keep key order, so this is the only stable order.
 * Numbers and yes/no values keep their type; a value under a key the schema defines as
 * `type: 'object'` (for example a quantity's `{value, unit}`) is edited as a flat, stringified
 * row. Anything else the form cannot edit (null, nested values, other objects) keeps its
 * original value in `raw`.
 */
export function attributesToRows(
	attributes: Record<string, unknown>,
	schema?: AttributesSchema | null
): AttributeRow[] {
	const props = schema?.properties ?? {};
	return Object.entries(attributes)
		.sort(([a], [b]) => compareKeys(a, b))
		.map(([key, value]): AttributeRow => {
			// Checked before the generic group-shape check below: a checklist's stored value is
			// also an array of plain objects, but it has its own fixed {text, done} shape rather
			// than a group's arbitrary, per-type sub-field columns.
			if (
				props[key]?.type === 'array' &&
				props[key]?.items?.type === 'object' &&
				readPropMeta(props[key]).kind === 'checklist' &&
				Array.isArray(value)
			) {
				return {
					key,
					value: value.map((item): ChecklistRow => {
						const row = isPlainObject(item) ? item : {};
						return { text: String(row.text ?? ''), done: row.done === true };
					})
				};
			}
			if (isGroupValue(value)) {
				return {
					key,
					value: value.map((entry) =>
						Object.fromEntries(Object.entries(entry).map(([k, v]) => [k, stringifyCell(v)]))
					),
					kind: 'json',
					raw: value
				};
			}
			if (
				props[key]?.type === 'array' &&
				props[key]?.items?.type === 'string' &&
				Array.isArray(value)
			) {
				return { key, value: value.map((v) => String(v)) };
			}
			if (props[key]?.type === 'object' && isPlainObject(value)) {
				return {
					key,
					value: Object.fromEntries(Object.entries(value).map(([k, v]) => [k, partText(k, v)]))
				};
			}
			if (typeof value === 'string') return { key, value };
			if (typeof value === 'number') return { key, value: String(value), kind: 'number' };
			if (typeof value === 'boolean') return { key, value: String(value), kind: 'boolean' };
			return { key, value: JSON.stringify(value) ?? '', kind: 'json', raw: value };
		});
}

function isOmittedWhenEmpty(prop: JsonSchemaProperty | undefined): boolean {
	if (!prop) return false;
	if (prop.type === 'number') return true;
	if (prop.type !== 'string') return false;
	// An empty string fails an anchored pattern, so an empty constrained text field is omitted.
	const p = prop as { pattern?: unknown; allOf?: unknown };
	return (
		'enum' in prop ||
		('format' in prop && prop.format === 'date') ||
		p.pattern !== undefined ||
		p.allOf !== undefined
	);
}

function coerceScalar(value: string, prop: JsonSchemaProperty | undefined): unknown {
	if (prop?.type === 'number') {
		const n = Number(value);
		return isNaN(n) ? value : n;
	}
	// An untouched checkbox has no unset state, so '' becomes false.
	if (prop?.type === 'boolean') return value === 'true';
	return value;
}

/**
 * Coerce an object-shaped value (e.g. a quantity's `{value, unit}`) against its sub-properties,
 * or `null` if every sub-value was blank (the whole thing is then omitted, as for a blank
 * scalar). A blank text sub-value like a unit is kept, matching a group's text cells.
 */
function coerceObjectValue(
	value: GroupRow,
	subProps: Record<string, JsonSchemaProperty>
): Record<string, unknown> | null {
	if (Object.values(value).every((v) => v === '')) return null;
	const entries = Object.entries(value)
		.map(([k, v]): [string, string] => [k, typeof v === 'string' ? v : ''])
		.filter(([k, v]) => !(v === '' && isOmittedWhenEmpty(subProps[k])))
		.map(
			([k, v]) =>
				[k, k === OUTLINE && v ? (JSON.parse(v) as unknown) : coerceScalar(v, subProps[k])] as const
		);
	return Object.fromEntries(entries);
}

/** Coerce one table row's cells against the group's sub-properties. */
function coerceGroupRow(
	row: GroupRow,
	subProps: Record<string, JsonSchemaProperty>
): Record<string, unknown> {
	return Object.fromEntries(
		Object.entries(row).flatMap(([k, v]): [string, unknown][] => {
			const sp = subProps[k];
			if (sp?.type === 'object' && typeof v !== 'string') {
				const coerced = coerceObjectValue(v, sp.properties ?? {});
				return coerced === null ? [] : [[k, coerced]];
			}
			const scalar = typeof v === 'string' ? v : '';
			return scalar === '' && isOmittedWhenEmpty(sp) ? [] : [[k, coerceScalar(scalar, sp)]];
		})
	);
}

/** Write a detail (a key the schema does not define) back with its own type. */
function detailEntry(key: string, row: AttributeRow): [string, unknown][] {
	if (row.raw !== undefined && (row.kind === 'json' || typeof row.value !== 'string')) {
		return [[key, row.raw]];
	}
	// A composite value with no defining schema (e.g. the type field was removed) has no
	// `raw` to fall back to; write it back as-is rather than losing the sub-values.
	if (typeof row.value !== 'string') return [[key, row.value]];
	if (row.kind === 'number') {
		if (row.value === '') return [];
		const n = Number(row.value);
		return [[key, isNaN(n) ? row.value : n]];
	}
	if (row.kind === 'boolean') return row.value === '' ? [] : [[key, row.value === 'true']];
	return [[key, row.value]];
}

/**
 * Convert edited rows into a typed `attributes` dict ready for the API.
 * Pass `schema` so number/boolean fields are emitted as real JS types.
 * Empty number, date and enum values are omitted rather than sent as empty strings.
 * Names are trimmed; details keep their own type and unchanged values are written back as stored.
 */
export function rowsToAttributes(
	rows: AttributeRow[],
	schema?: AttributesSchema | null
): Record<string, unknown> {
	const props = schema?.properties ?? {};
	return Object.fromEntries(
		rows
			.filter((row) => row.key.trim() !== '')
			.flatMap((row): [string, unknown][] => {
				const key = row.key.trim();
				const prop = Object.hasOwn(props, key) ? props[key] : undefined;
				if (!prop) return detailEntry(key, row);
				if (typeof row.value !== 'string') {
					if (
						prop.type === 'array' &&
						prop.items?.type === 'object' &&
						readPropMeta(prop).kind === 'checklist' &&
						Array.isArray(row.value)
					) {
						// A blank item (no text typed in yet) is dropped, its tick along with it;
						// an entirely blank checklist omits the key, same as an ordered list.
						const items = (row.value as ChecklistRow[]).filter((r) => r.text.trim() !== '');
						return items.length === 0 ? [] : [[key, items]];
					}
					if (prop.type === 'array' && prop.items?.type === 'object' && Array.isArray(row.value)) {
						const subProps = prop.items.properties ?? {};
						return [[key, (row.value as GroupRow[]).map((gr) => coerceGroupRow(gr, subProps))]];
					}
					if (prop.type === 'array' && prop.items?.type === 'string' && Array.isArray(row.value)) {
						// A blank item (e.g. a fresh "Add item" row not yet typed into) is dropped,
						// same as any other blank scalar; an entirely blank list omits the key.
						const items = (row.value as string[]).filter((v) => v.trim() !== '');
						return items.length === 0 ? [] : [[key, items]];
					}
					if (prop.type === 'object' && !Array.isArray(row.value)) {
						const coerced = coerceObjectValue(row.value, prop.properties ?? {});
						return coerced === null ? [] : [[key, coerced]];
					}
					return [[key, row.value]];
				}
				if (row.value === '' && isOmittedWhenEmpty(prop)) return [];
				if (prop.type === 'number') {
					if (row.value === '') return [];
					const n = Number(row.value);
					return isNaN(n) ? [[key, row.value]] : [[key, n]];
				}
				// An empty top-level boolean means "not recorded", not false.
				if (prop.type === 'boolean' && row.value === '') return [];
				if (prop.type === 'boolean') return [[key, row.value === 'true']];
				return [[key, row.value]];
			})
	);
}

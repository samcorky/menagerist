import type { TargetKind } from '$lib/api/client';
import type { SourceRow } from '$lib/enrich-from';
import { coreForProp } from '$lib/field-types/core';
import { archivedKeys } from '$lib/schema-meta';
import type { AttributesSchema } from '$lib/schema-types';

// The choices remembered for a type's sources, source field → item field, as the item type editor
// shows, changes and forgets them (#1154). They are first made when a review is applied.

export type MappingTarget = { key: string; label: string };

type Fields = Pick<AttributesSchema, 'properties'>;

/** Every item has these, so any type's source may send a field to them. */
export const CORE_TARGETS: readonly MappingTarget[] = [
	{ key: 'name', label: 'Name' },
	{ key: 'description', label: 'Description' },
	{ key: 'tags', label: 'Tags' }
];

/** The kinds of field a source's value can be written to. */
const FILLABLE: Record<TargetKind, true> = {
	text: true,
	longtext: true,
	number: true,
	date: true,
	partialdate: true,
	url: true,
	tags: true,
	list: true,
	choice: true,
	multichoice: true
};

/** Where a source's field can be sent on a type: the core fields, then the parent's and its own. */
export function mappingTargets(
	schema: Fields | null,
	parentSchema: Fields | null
): MappingTarget[] {
	const own = [parentSchema, schema].flatMap((part) => {
		const archived = archivedKeys(part);
		return Object.entries(part?.properties ?? {})
			.filter(([key, prop]) => !archived.has(key) && (coreForProp(prop)?.kind ?? '') in FILLABLE)
			.map(([key, prop]) => ({ key, label: prop.title || key }));
	});
	return [...CORE_TARGETS, ...own];
}

function remapped(
	rows: SourceRow[],
	provider: string,
	change: (mapping: Record<string, string>) => Record<string, string>
): SourceRow[] {
	return rows.map((row) =>
		row.provider === provider ? { ...row, mapping: change(row.mapping) } : row
	);
}

export function setMapping(
	rows: SourceRow[],
	provider: string,
	sourceField: string,
	target: string
): SourceRow[] {
	return remapped(rows, provider, (mapping) => ({ ...mapping, [sourceField]: target }));
}

/** Drop a choice, so the source's field is matched by name again. */
export function forgetMapping(
	rows: SourceRow[],
	provider: string,
	sourceField: string
): SourceRow[] {
	return remapped(rows, provider, (mapping) =>
		Object.fromEntries(Object.entries(mapping).filter(([field]) => field !== sourceField))
	);
}

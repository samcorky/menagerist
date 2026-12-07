import { isSectionItem, normalise } from '$lib/layout';
import { readPropMeta } from '$lib/prop-meta';
import { readSchemaMeta } from '$lib/schema-meta';

// The sets an item's media is kept in (#1206). A set is a media field of the item's type; a file
// names it by the field's key, and a file with no key, or one the type no longer has, is in the
// default set, so a type losing a set never hides or deletes its files.

export type MediaSet = {
	key: string;
	label: string;
	/** Whether the set takes pictures only. */
	imagesOnly: boolean;
	/** Whether a picture in the set may be the item's cover. */
	canBeCover: boolean;
};

/** The set every item has: files with no set, or one that has gone. */
export const DEFAULT_SET = { label: 'Photos' } as const;

type SchemaLike =
	{ properties?: Record<string, unknown>; [member: string]: unknown } | null | undefined;

/** The sets a type defines, in the type's field layout, leaving out archived ones. */
export function mediaSetsOf(schema: SchemaLike): MediaSet[] {
	const properties = schema?.properties ?? {};
	// Stored objects lose their key order, so the layout says where each field goes.
	const layout = normalise(readSchemaMeta(schema ?? {}).layout, properties);
	const keys = layout.flatMap((item) =>
		(isSectionItem(item) ? item.items : [item]).map((i) => i.key)
	);
	return keys.flatMap((key) => {
		const prop = properties[key] as object;
		const meta = readPropMeta(prop);
		if (meta.kind !== 'media') return [];
		const title = (prop as { title?: unknown }).title;
		return [
			{
				key,
				label: typeof title === 'string' && title ? title : key,
				imagesOnly: meta.display === 'images',
				canBeCover: meta.cover !== 'no'
			}
		];
	});
}

/** The set a file's key names, or null for the default set. */
export function setFor(sets: readonly MediaSet[], key: string | null | undefined): MediaSet | null {
	return sets.find((set) => set.key === key) ?? null;
}

/** The key to keep for a file: its set's key, or null where the set has gone. */
export function setKeyFor(
	sets: readonly MediaSet[],
	key: string | null | undefined
): string | null {
	return setFor(sets, key)?.key ?? null;
}

export type SetGroup<T> = { set: MediaSet | null; files: T[] };

/**
 * Sort files into the type's sets: the default set first, then each set in order, even when empty
 * so every one can be added to. A file whose set the type no longer has stays in the default set.
 */
export function groupBySet<T extends { field_key?: string | null }>(
	sets: readonly MediaSet[],
	files: readonly T[]
): SetGroup<T>[] {
	const groups: SetGroup<T>[] = [
		{ set: null, files: [] },
		...sets.map((set) => ({ set, files: [] as T[] }))
	];
	for (const file of files) {
		const group = groups.find((g) => g.set !== null && g.set.key === file.field_key) ?? groups[0];
		group.files.push(file);
	}
	return groups;
}

/** Whether a set takes a file of this type: a pictures-only set takes pictures alone. */
export function acceptsFile(set: MediaSet | null, contentType: string): boolean {
	return !set?.imagesOnly || contentType.startsWith('image/');
}

/** Whether a picture in this set may be the item's cover. The default set always may. */
export function coverAllowed(set: MediaSet | null): boolean {
	return set?.canBeCover ?? true;
}

export type Destination = { key: string | null; label: string };

/** Where a file can be moved: every other set that takes it, and the default set from any set. */
export function destinations(
	sets: readonly MediaSet[],
	file: { content_type: string; field_key?: string | null }
): Destination[] {
	if (sets.length === 0) return [];
	const current = setKeyFor(sets, file.field_key);
	const options: Destination[] = [
		{ key: null, label: DEFAULT_SET.label },
		...sets
			.filter((set) => acceptsFile(set, file.content_type))
			.map((set) => ({ key: set.key, label: set.label }))
	];
	return options.filter((option) => option.key !== current);
}

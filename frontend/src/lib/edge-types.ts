import { listEdgeTypes, type EdgeTypeResponse } from '$lib/api/client';
import { readPages } from '$lib/paging';

const PAGE_SIZE = 100;

type Related = { slug: string; label: string; parent?: string | null };

/** Read every connection type, following the Link header's next cursor; null if any page fails. */
export async function fetchAllEdgeTypes(): Promise<EdgeTypeResponse[] | null> {
	const { rows, ok } = await readPages<EdgeTypeResponse>((after) =>
		listEdgeTypes({ query: { after, limit: PAGE_SIZE } })
	);
	return ok ? rows : null;
}

/** The subtypes of the connection type `slug`, in the order given. */
export function subtypesOf<T extends Related>(slug: string, types: readonly T[]): T[] {
	return types.filter((type) => type.parent === slug);
}

/** The name of the parent of `type`, or null where it has none among `types`. */
export function parentName(type: Related, types: readonly Related[]): string | null {
	if (!type.parent) return null;
	return types.find((t) => t.slug === type.parent)?.label ?? null;
}

/** "Family › Parent of" for a subtype, and its own label otherwise. */
export function familyLabel(type: Related, types: readonly Related[]): string {
	const parent = parentName(type, types);
	return parent === null ? type.label : `${parent} › ${type.label}`;
}

/** `types` with each family together, parent first, where the first of the family was listed. */
export function inFamilyOrder<T extends Related>(types: readonly T[]): T[] {
	const bySlug = new Map(types.map((type) => [type.slug, type]));
	const placed = new Set<string>();
	const ordered: T[] = [];
	for (const type of types) {
		if (placed.has(type.slug)) continue;
		const head = (type.parent ? bySlug.get(type.parent) : undefined) ?? type;
		for (const member of [head, ...subtypesOf(head.slug, types)]) {
			if (placed.has(member.slug)) continue;
			placed.add(member.slug);
			ordered.push(member);
		}
	}
	return ordered;
}

/**
 * Each type as a connection of it is made and shown: a subtype with its parent's fields and,
 * where it sets none, its parent's item type limits. Not for the type editor, which changes
 * only what the type itself defines.
 */
export function asApplied(types: readonly EdgeTypeResponse[]): EdgeTypeResponse[] {
	return types.map((type) => ({
		...type,
		attributes_schema: type.effective_schema ?? type.attributes_schema,
		source_types: type.effective_source_types ?? type.source_types,
		target_types: type.effective_target_types ?? type.target_types
	}));
}

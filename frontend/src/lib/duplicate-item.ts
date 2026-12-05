import type { DuplicateNodeRequest, EdgeTypeResponse } from '$lib/api/client';
import { connectionChoices, type ConnectionChoice } from '$lib/capture-connection';
import { allowsItemType, parentsByType, type ParentsByType } from '$lib/connection-limits';

/** What a copy takes from the original besides its details and tags. */
export type DuplicateChoices = {
	connections: boolean;
	media: boolean;
	cover: boolean;
	collections: boolean;
};

/** Connections, media and the cover start off; a copy usually joins the same collections. */
export const DEFAULT_DUPLICATE_CHOICES: DuplicateChoices = {
	connections: false,
	media: false,
	cover: false,
	collections: true
};

/** The name offered for a copy of `name`. */
export function defaultCopyName(name: string): string {
	return `Copy of ${name}`;
}

/** A copy made as another type, and whether it takes what that type has no field for. */
export type Retype = { type: string | null; keepRest: boolean };

/** The request body for copying an item under `name` with the given choices. */
export function duplicateBody(
	name: string,
	choices: DuplicateChoices,
	retype?: Retype
): DuplicateNodeRequest {
	return {
		name: name.trim(),
		copy_relationships: choices.connections,
		copy_media: choices.media,
		copy_cover: choices.cover,
		copy_collections: choices.collections,
		...(retype && {
			...(retype.type === null ? { clear_type: true } : { type: retype.type }),
			keep_unmatched: retype.keepRest
		})
	};
}

/**
 * The name to show once the type is chosen: a copy of another type is usually the same thing by
 * name, so the offered "Copy of …" gives way to it. A name the person typed is left alone.
 */
export function nameForType(current: string, original: string, changed: boolean): string {
	const [from, to] = changed
		? [defaultCopyName(original), original]
		: [original, defaultCopyName(original)];
	return current === from ? to : current;
}

type ItemType = { slug: string; label: string; parent?: string | null };

/** The item types to choose from, by name, each subtype after its parent. */
export function typeOptions(types: readonly ItemType[]): { value: string; label: string }[] {
	const labels = new Map(types.map((type) => [type.slug, type.label]));
	return types
		.map((type) => {
			const parent = type.parent ? labels.get(type.parent) : undefined;
			return { value: type.slug, label: parent ? `${parent} › ${type.label}` : type.label };
		})
		.sort((a, b) => a.label.localeCompare(b.label));
}

/** The ways the original can be connected to a copy of `copyType`, read from the original. */
export function linksToOriginal(
	edgeTypes: EdgeTypeResponse[],
	originalType: string | null,
	copyType: string | null,
	parents: ParentsByType = parentsByType([])
): ConnectionChoice[] {
	return connectionChoices(edgeTypes, originalType, parents).filter((choice) =>
		allowsItemType(choice.pickedTypes, copyType, parents)
	);
}

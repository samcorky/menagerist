import type { EdgeTypeResponse } from '$lib/api/client';
import { allowsItemType, parentsByType } from '$lib/connection-limits';
import { foldText } from '$lib/fold-text';

/** One way to create the item being connected to: as a type, or with none (both null). */
export type CreateChoice = { type: string | null; label: string | null };

export type CreateOffer = { name: string; choices: CreateChoice[] };

type ItemType = { slug: string; label: string; parent?: string | null };

/**
 * What the connect box offers to create for the chosen relationship: the typed name, or this
 * item's own while nothing is typed, as each item type the other end allows. An end with no
 * limit also allows an item with no type. Null where there is nothing to offer, which includes a
 * name already among the `picked` items, so a second one is not made by accident.
 */
export function createOffer(
	relationship: Pick<EdgeTypeResponse, 'target_types'> | undefined,
	types: readonly ItemType[],
	search: string,
	itemName: string,
	picked: readonly string[] = []
): CreateOffer | null {
	const name = search.trim() || itemName.trim();
	if (!relationship || !name) return null;
	if (picked.some((other) => other.toLowerCase() === name.toLowerCase())) return null;
	const parents = parentsByType(types);
	const choices: CreateChoice[] = types
		.filter((type) => allowsItemType(relationship.target_types, type.slug, parents))
		.map((type) => ({ type: type.slug, label: type.label }));
	if (allowsItemType(relationship.target_types, null)) choices.unshift({ type: null, label: null });
	return choices.length > 0 ? { name, choices } : null;
}

/** Whether an item is already called this, so it is offered before another is made. */
export function isNamed(item: { name: string }, name: string): boolean {
	return foldText(item.name.trim()) === foldText(name.trim());
}

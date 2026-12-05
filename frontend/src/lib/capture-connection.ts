import type { EdgeTypeResponse } from '$lib/api/client';
import { allowsItemType, type ParentsByType } from '$lib/connection-limits';
import { inFamilyOrder, parentName } from '$lib/edge-types';

/** One way a new item can be connected: a connection type, read from one end. */
export type ConnectionChoice = {
	/** Stable across loads, so a remembered choice can be found again. */
	key: string;
	typeSlug: string;
	/** The new item sits at the target end, so the picked item reads the connection. */
	reverse: boolean;
	/** How the new item reads it, e.g. "Stored in". */
	label: string;
	/** The name of the type's parent, such as "Family"; unset for a top-level type. */
	family?: string;
	/** The item types the picked item may be; empty allows any. */
	pickedTypes: readonly string[];
};

export type RememberedConnection = {
	key: string;
	target: { id: string; name: string };
};

/**
 * Every way to read each connection type from the new item: by its label, and by its reverse
 * label where it has one ("Stored in" and "Contains").
 *
 * With `newItemType` given (null for an untyped item), only the readings its type allows are
 * kept: the new item sits at the source end of a forward reading and the target end of a reverse
 * one, and each connection type's limits apply to its own end.
 */
export function connectionChoices(
	types: EdgeTypeResponse[],
	newItemType?: string | null,
	parents?: ParentsByType
): ConnectionChoice[] {
	const filter = newItemType !== undefined;
	return inFamilyOrder(types).flatMap((type) => {
		const choices: ConnectionChoice[] = [];
		const family = parentName(type, types) ?? undefined;
		if (!filter || allowsItemType(type.source_types, newItemType, parents)) {
			choices.push({
				key: `${type.slug}:forward`,
				typeSlug: type.slug,
				reverse: false,
				label: type.label,
				family,
				pickedTypes: type.target_types ?? []
			});
		}
		// A relationship with no direction reads the same from both ends, so it is listed once,
		// running from the far end only where its limits do not let it start here.
		const named = reverseName(type);
		const label = named ?? (choices.length === 0 ? type.label : null);
		if (label && (!filter || allowsItemType(type.target_types, newItemType, parents))) {
			choices.push({
				key: `${type.slug}:reverse`,
				typeSlug: type.slug,
				reverse: true,
				label,
				family,
				pickedTypes: type.source_types ?? []
			});
		}
		return choices;
	});
}

/** A reading as a list shows it: under its family's name where it has one. */
export function choiceText(choice: Pick<ConnectionChoice, 'label' | 'family'>): string {
	return choice.family ? `${choice.family} › ${choice.label}` : choice.label;
}

/**
 * What a relationship is called from its target end: its reverse name, or for a directed one
 * without, its name marked as read the other way. Null where both ends read the same.
 */
export function reverseName(type: {
	label: string;
	reverse_label?: string | null;
	directional?: boolean;
}): string | null {
	if (type.reverse_label) return type.reverse_label;
	return type.directional ? `${type.label} (other way round)` : null;
}

/**
 * The request that connects a new item to the picked one. `source_id` is the new item and the
 * connection runs to the picked item, or back from it for a reverse reading.
 */
export function connectionBody(choice: ConnectionChoice, newItemId: string, targetId: string) {
	return {
		source_id: newItemId,
		target_ids: [targetId],
		type: choice.typeSlug,
		reverse: choice.reverse
	};
}

/**
 * The readings to list for what is typed (matched against the reading's name or its type's
 * slug), leaving out any that does not allow one of the items already picked.
 */
export function matchingChoices(
	choices: readonly ConnectionChoice[],
	search: string,
	pickedItemTypes: readonly (string | null | undefined)[],
	parents?: ParentsByType
): ConnectionChoice[] {
	const text = search.trim().toLowerCase();
	return choices.filter(
		(choice) =>
			(choiceText(choice).toLowerCase().includes(text) || choice.typeSlug.includes(text)) &&
			pickedItemTypes.every((type) => allowsItemType(choice.pickedTypes, type, parents))
	);
}

/** The reading whose name is typed out in full, whatever its case. */
export function choiceNamed(
	choices: readonly ConnectionChoice[],
	name: string
): ConnectionChoice | undefined {
	const text = name.trim().toLowerCase();
	return choices.find((choice) => choice.label.toLowerCase() === text);
}

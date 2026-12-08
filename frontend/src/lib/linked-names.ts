import { getContext, hasContext, setContext } from 'svelte';
import type { TypeLook } from '$lib/item-type-look';
import type { EdgeTypeResponse } from '$lib/api/client';
import type { ConnectionChoice } from '$lib/capture-connection';
import { choiceText } from '$lib/capture-connection';
import { allowsItemType, type ParentsByType } from '$lib/connection-limits';
import { foldText } from '$lib/fold-text';

/** The few things a linked name needs of the item it goes to. */
export type LinkedItem = { id: string; name: string; type?: string | null };

/** One way a name's item could be connected to the item the name is on. */
export type Way = { key: string; label: string; typeSlug: string; reverse: boolean };

/**
 * A linked name's item, with how its type looks for the icon before the name, the ways it could
 * be connected (none once it is, or where no connection type fits), and a call to make the one
 * the person picks.
 */
export type ResolvedName = LinkedItem & {
	look: TypeLook | null;
	ways: Way[];
	connect: (way: Way) => Promise<void>;
};

/** Looks a name up: the one item of the person's it names, or undefined (none, or several). */
export type NameLinks = (name: string) => ResolvedName | undefined;

const KEY = Symbol('name-links');

/** Offer an item page's name links to the widgets below it that show its fields. */
export function provideNameLinks(links: NameLinks): void {
	setContext(KEY, links);
}

/** The name links offered above, or undefined where none are (a preview, a settings page). */
export function nameLinks(): NameLinks | undefined {
	return hasContext(KEY) ? getContext<NameLinks>(KEY) : undefined;
}

/** A name longer than this is a sentence, not the name of a thing. */
const LONGEST_NAME = 80;

/**
 * The item types a name in one of an item's fields is looked for among: the types at the far
 * end of every connection type that has the item's type at one end. An end with no limit says
 * nothing about what is likely, so a connection type with an open end offers nothing.
 */
export function typesToLookIn(
	itemType: string | null | undefined,
	edgeTypes: readonly Pick<EdgeTypeResponse, 'source_types' | 'target_types'>[],
	parents?: ParentsByType
): string[] {
	const found = new Set<string>();
	for (const type of edgeTypes) {
		if (type.source_types.length === 0 || type.target_types.length === 0) continue;
		if (allowsItemType(type.source_types, itemType, parents)) {
			type.target_types.forEach((slug) => found.add(slug));
		}
		if (allowsItemType(type.target_types, itemType, parents)) {
			type.source_types.forEach((slug) => found.add(slug));
		}
	}
	return [...found];
}

/** The names a text or list value holds, each trimmed; other kinds and long text hold none. */
export function namesIn(kind: string | undefined, value: unknown): string[] {
	const raw =
		kind === 'text' ? [value] : kind === 'list' && Array.isArray(value) ? (value as unknown[]) : [];
	return raw
		.filter((part): part is string => typeof part === 'string')
		.map((part) => part.trim())
		.filter((part) => part !== '' && part.length <= LONGEST_NAME);
}

/**
 * Each name that is exactly one item among `candidates`, ignoring case and accents, matched to
 * it. A name that is no item, or is several (a "which one?" for later), is left out. Only items
 * of `lookIn` types count, and never `selfId`, the item the names are on.
 */
export function linkNames(
	names: readonly string[],
	candidates: readonly LinkedItem[],
	lookIn: readonly string[],
	selfId: string,
	parents?: ParentsByType
): Map<string, LinkedItem> {
	const links = new Map<string, LinkedItem>();
	if (lookIn.length === 0) return links;
	// Several searches can answer with the same item; it is still one.
	const items = [...new Map(candidates.map((item) => [item.id, item])).values()];
	for (const name of names) {
		const key = foldText(name);
		const same = items.filter(
			(item) =>
				item.id !== selfId &&
				foldText(item.name) === key &&
				allowsItemType(lookIn, item.type, parents)
		);
		if (same.length === 1) links.set(key, same[0]);
	}
	return links;
}

/**
 * The ways an item of `otherType` can be connected to the item the choices were made for: the
 * choices whose far end allows it, none when the two are connected already.
 */
export function waysToConnect(
	choices: readonly ConnectionChoice[],
	otherType: string | null | undefined,
	connected: boolean,
	parents?: ParentsByType
): Way[] {
	if (connected) return [];
	return choices
		.filter((choice) => allowsItemType(choice.pickedTypes, otherType, parents))
		.map((choice) => ({
			key: choice.key,
			label: choiceText(choice),
			typeSlug: choice.typeSlug,
			reverse: choice.reverse
		}));
}

/** The ends of the connection `way` makes between the item the name is on and the one it names. */
export function endsOf(way: Way, selfId: string, otherId: string) {
	return way.reverse
		? { source_id: otherId, target_id: selfId }
		: { source_id: selfId, target_id: otherId };
}

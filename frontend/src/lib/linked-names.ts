import { getContext, hasContext, setContext } from 'svelte';
import type { TypeLook } from '$lib/item-type-look';
import type { EdgeTypeResponse } from '$lib/api/client';
import type { ConnectionChoice } from '$lib/capture-connection';
import { choiceText } from '$lib/capture-connection';
import { allowsItemType, type ParentsByType } from '$lib/connection-limits';
import { foldText } from '$lib/fold-text';

/** The few things a linked name needs of the item it goes to. */
export type LinkedItem = {
	id: string;
	name: string;
	type?: string | null;
	description?: string | null;
	created_at?: string;
};

/** One way a name's item could be connected to the item the name is on. */
export type Way = { key: string; label: string; typeSlug: string; reverse: boolean };

/**
 * A linked name's item, with how its type looks for the icon before the name, the ways it could
 * be connected (none once it is, or where no connection type fits), and a call to make the one
 * the person picks.
 */
/**
 * The line that tells two items of one name apart: their type, then their description, or when
 * there is none, when they were added.
 */
export function tellApart(
	item: LinkedItem,
	typeLabel: string | undefined,
	added: (value: string) => string
): string {
	const about = item.description?.trim() || (item.created_at && `Added ${added(item.created_at)}`);
	return [typeLabel, about].filter(Boolean).join(' · ');
}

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

const CHOICES_KEY = Symbol('name-choices');

/** Looks a name up that is several of the person's items: each of them, or none. */
export type NameChoices = (name: string) => ResolvedName[];

/** Offer the names that are several items, so each can ask which one is meant. */
export function provideNameChoices(choices: NameChoices): void {
	setContext(CHOICES_KEY, choices);
}

/** The name choices offered above, or undefined where none are. */
export function nameChoices(): NameChoices | undefined {
	return hasContext(CHOICES_KEY) ? getContext<NameChoices>(CHOICES_KEY) : undefined;
}

/** The name links offered above, or undefined where none are (a preview, a settings page). */
export function nameLinks(): NameLinks | undefined {
	return hasContext(KEY) ? getContext<NameLinks>(KEY) : undefined;
}

/** A name longer than this is a sentence, not the name of a thing. */
const LONGEST_NAME = 80;

/**
 * The item types a name in one of an item's fields is looked for among: the types at the far
 * end of every connection type that has the item's type at one end. The item's own end may be
 * open to any type; a far end with no limit says nothing about what is likely, so it offers
 * nothing.
 */
export function typesToLookIn(
	itemType: string | null | undefined,
	edgeTypes: readonly Pick<EdgeTypeResponse, 'source_types' | 'target_types'>[],
	parents?: ParentsByType
): string[] {
	const found = new Set<string>();
	for (const type of edgeTypes) {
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
 * Each name's items among `candidates`, ignoring case and accents: only items of `lookIn`
 * types, never `selfId` (the item the names are on), each once however many searches returned
 * it. A name no item has is left out.
 */
function itemsNamed(
	names: readonly string[],
	candidates: readonly LinkedItem[],
	lookIn: readonly string[],
	selfId: string,
	parents?: ParentsByType
): Map<string, LinkedItem[]> {
	const found = new Map<string, LinkedItem[]>();
	const items = [...new Map(candidates.map((item) => [item.id, item])).values()];
	for (const name of names) {
		const key = foldText(name);
		const same = items.filter(
			(item) =>
				item.id !== selfId &&
				foldText(item.name) === key &&
				// An empty `lookIn` allows any type; callers that mean none do not ask.
				allowsItemType(lookIn, item.type, parents)
		);
		if (same.length > 0) found.set(key, same);
	}
	return found;
}

/**
 * Each name that is exactly one item among `candidates`, matched to it. A name that is no item,
 * or is several (see `severalNamed`), is left out.
 */
export function linkNames(
	names: readonly string[],
	candidates: readonly LinkedItem[],
	lookIn: readonly string[],
	selfId: string,
	parents?: ParentsByType
): Map<string, LinkedItem> {
	if (lookIn.length === 0) return new Map();
	const links = new Map<string, LinkedItem>();
	for (const [key, same] of itemsNamed(names, candidates, lookIn, selfId, parents)) {
		if (same.length === 1) links.set(key, same[0]);
	}
	return links;
}

/** Each name that is two items or more, with them: a choice for the person, never a guess. */
export function severalNamed(
	names: readonly string[],
	candidates: readonly LinkedItem[],
	lookIn: readonly string[],
	selfId: string,
	parents?: ParentsByType
): Map<string, LinkedItem[]> {
	if (lookIn.length === 0) return new Map();
	const several = new Map<string, LinkedItem[]>();
	for (const [key, same] of itemsNamed(names, candidates, lookIn, selfId, parents)) {
		if (same.length > 1) several.set(key, same);
	}
	return several;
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

/** An item as a search returns it, with the values in its fields. */
export type SearchedItem = LinkedItem & { attributes?: Record<string, unknown> };

/** Whether a field's value is, or among its list entries holds, exactly `key` (folded). */
function holds(value: unknown, key: string): boolean {
	if (typeof value === 'string') return foldText(value.trim()) === key;
	return Array.isArray(value) && value.some((entry) => holds(entry, key));
}

/**
 * The items that name `name` in one of their fields, the other way round from `linkNames`: only
 * items of `lookIn` types, never `selfId`, each once. A name is a whole value, or a whole entry
 * of a list, matched ignoring case and accents.
 */
export function itemsNaming(
	name: string,
	candidates: readonly SearchedItem[],
	lookIn: readonly string[],
	selfId: string,
	parents?: ParentsByType
): LinkedItem[] {
	const key = foldText(name.trim());
	if (key === '' || lookIn.length === 0) return [];
	const found = new Map<string, LinkedItem>();
	for (const item of candidates) {
		if (item.id === selfId || !allowsItemType(lookIn, item.type, parents)) continue;
		if (Object.values(item.attributes ?? {}).some((value) => holds(value, key))) {
			found.set(item.id, { id: item.id, name: item.name, type: item.type });
		}
	}
	return [...found.values()];
}

/** How many turned-down suggestions are remembered; the server refuses more. */
const MOST_DISMISSED = 500;

/** The suggestion that `otherId` is what a name on `selfId` means, as it is remembered. */
export function dismissalKey(selfId: string, otherId: string): string {
	return `${selfId}:${otherId}`;
}

/** The remembered dismissals with one more, the oldest dropped once there are too many. */
export function withDismissed(dismissed: readonly string[], key: string): string[] {
	return [...dismissed.filter((other) => other !== key), key].slice(-MOST_DISMISSED);
}

/** A web address, or text with no letter in it (a code, a year), is not the name of a thing. */
export function readsAsName(name: string): boolean {
	return /\p{L}/u.test(name) && !/^https?:\/\//i.test(name);
}

/**
 * The items a name might mean where nothing says what type to expect: every item of that name,
 * of any type. They are only suggested, never linked, and a name already linked or asked about
 * (`taken`, folded) is left out, as is a suggestion the person turned down.
 */
export function suggestedNames(
	names: readonly string[],
	candidates: readonly LinkedItem[],
	taken: ReadonlySet<string>,
	selfId: string,
	dismissed: ReadonlySet<string>
): Map<string, LinkedItem[]> {
	const asked = names.filter((name) => readsAsName(name) && !taken.has(foldText(name)));
	const found = new Map<string, LinkedItem[]>();
	for (const [name, items] of itemsNamed(asked, candidates, [], selfId)) {
		const kept = items.filter((item) => !dismissed.has(dismissalKey(selfId, item.id)));
		if (kept.length > 0) found.set(name, kept);
	}
	return found;
}

const SUGGESTIONS_KEY = Symbol('name-suggestions');

/** A suggested item, with a way to say it is not what the name means. */
export type Suggestion = ResolvedName & { dismiss: () => Promise<void> };

export type NameSuggestions = (name: string) => Suggestion[];

export function provideNameSuggestions(suggestions: NameSuggestions): void {
	setContext(SUGGESTIONS_KEY, suggestions);
}

export function nameSuggestions(): NameSuggestions | undefined {
	return hasContext(SUGGESTIONS_KEY) ? getContext<NameSuggestions>(SUGGESTIONS_KEY) : undefined;
}

/** One way to make an item from a name: the type to give it and how it would be connected. */
export type CreateOffer = { type: string; typeLabel: string; way: Way };

/**
 * The items a name that is none of the person's could be made into: for every way the item can
 * be connected, each type that way's far end names. A far end open to any type says nothing
 * about what the name is, so it offers nothing, and a type that no longer exists is skipped.
 */
export function createOffers(
	choices: readonly ConnectionChoice[],
	types: readonly { slug: string; label: string }[]
): CreateOffer[] {
	const labels = new Map(types.map((type) => [type.slug, type.label]));
	return choices.flatMap((choice) =>
		choice.pickedTypes.flatMap((type) => {
			const typeLabel = labels.get(type);
			if (typeLabel === undefined) return [];
			return [
				{
					type,
					typeLabel,
					way: {
						key: choice.key,
						label: choiceText(choice),
						typeSlug: choice.typeSlug,
						reverse: choice.reverse
					}
				}
			];
		})
	);
}

/** What a name that is none of the person's items could be made into, and a call to make it. */
export type NameCreation = { offers: CreateOffer[]; create: (offer: CreateOffer) => Promise<void> };

export type NameCreates = (name: string) => NameCreation | undefined;

const CREATES_KEY = Symbol('name-creates');

/** Offer an item page's way to make an item from a name nothing matches. */
export function provideNameCreates(creates: NameCreates): void {
	setContext(CREATES_KEY, creates);
}

export function nameCreates(): NameCreates | undefined {
	return hasContext(CREATES_KEY) ? getContext<NameCreates>(CREATES_KEY) : undefined;
}

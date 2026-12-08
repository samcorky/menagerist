import { everythingQuery } from '$lib/dashboard';
import { measuresFromSetting } from '$lib/home-totals';
import { OFFLINE_PREFERENCES, preferences, type PreferenceOutcome } from '$lib/preferences.svelte';
import { offlineController } from '$lib/offline.svelte';
import type { Query } from '$lib/query/types';
import { collectionTotalsQuery, type Total } from '$lib/totals';

// The cards on Home: a hidden per-person setting holding a list, so they follow the person to
// every device. A card is a title, the items it looks at (everything, or one collection) and
// its own totals, each perhaps split by item type or tag.
const KEY = 'home.cards';

/** As many as the server keeps. */
export const MAX_HOME_CARDS = 6;
export const MAX_CARD_TITLE = 80;
export const CARDS_FULL = `Home shows up to ${MAX_HOME_CARDS} cards. Remove one first.`;

export type HomeCard = {
	id: string;
	title: string;
	/** The collection the card looks at; null for every item. */
	collection: string | null;
	measures: Total[];
};

const text = (value: unknown): string | null =>
	typeof value === 'string' && value !== '' ? value : null;

/** The cards in a setting's value; anything that is not a card is left out. */
export function cardsFromSetting(value: unknown): HomeCard[] {
	if (!Array.isArray(value)) return [];
	return value.flatMap((entry) => {
		if (typeof entry !== 'object' || entry === null) return [];
		const raw = entry as Record<string, unknown>;
		const id = text(raw.id);
		const title = text(raw.title);
		if (id === null || title === null) return [];
		return [
			{ id, title, collection: text(raw.collection), measures: measuresFromSetting(raw.measures) }
		];
	});
}

export const homeCards = (): HomeCard[] => cardsFromSetting(preferences.value(KEY));

/** The items a card looks at. */
export const cardQuery = (card: Pick<HomeCard, 'collection'>): Query =>
	card.collection === null ? everythingQuery() : collectionTotalsQuery(card.collection);

/** Why a card can't be added or changed now, or null when it can. */
export function cardsBlocked(adding: boolean): string | null {
	if (offlineController.offline) return OFFLINE_PREFERENCES;
	return adding && homeCards().length >= MAX_HOME_CARDS ? CARDS_FULL : null;
}

const newId = (): string =>
	typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
		? crypto.randomUUID()
		: 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
				const r = Math.floor(Math.random() * 16);
				return (c === 'x' ? r : (r % 4) + 8).toString(16);
			});

function save(cards: HomeCard[]): Promise<PreferenceOutcome> {
	return preferences.save(KEY, cards);
}

/** Add a card, last, with no totals yet. */
export function addCard(title: string, collection: string | null): Promise<PreferenceOutcome> {
	const blocked = cardsBlocked(true);
	if (blocked) return Promise.resolve({ ok: false, message: blocked });
	return save([...homeCards(), { id: newId(), title, collection, measures: [] }]);
}

/** Change one card (its title, what it looks at or its totals). */
export function changeCard(
	id: string,
	changes: Partial<Omit<HomeCard, 'id'>>
): Promise<PreferenceOutcome> {
	const blocked = cardsBlocked(false);
	if (blocked) return Promise.resolve({ ok: false, message: blocked });
	return save(homeCards().map((card) => (card.id === id ? { ...card, ...changes } : card)));
}

/** Take a card off Home. */
export function removeCard(id: string): Promise<PreferenceOutcome> {
	const blocked = cardsBlocked(false);
	if (blocked) return Promise.resolve({ ok: false, message: blocked });
	return save(homeCards().filter((card) => card.id !== id));
}

/** The cards with one swapped with its neighbour, or null when it cannot go that way. */
export function movedCards(cards: readonly HomeCard[], id: string, by: -1 | 1): HomeCard[] | null {
	const from = cards.findIndex((card) => card.id === id);
	const to = from + by;
	if (from < 0 || to < 0 || to >= cards.length) return null;
	const next = [...cards];
	[next[from], next[to]] = [next[to], next[from]];
	return next;
}

/** Which ways a card can move: not up from the top, nor down from the bottom. */
export function canMoveCard(
	cards: readonly HomeCard[],
	id: string
): { up: boolean; down: boolean } {
	return { up: movedCards(cards, id, -1) !== null, down: movedCards(cards, id, 1) !== null };
}

/** Move a card up or down one place. It shows at once and goes back if it cannot be saved. */
export function moveCard(id: string, by: -1 | 1): Promise<PreferenceOutcome> {
	const blocked = cardsBlocked(false);
	if (blocked) return Promise.resolve({ ok: false, message: blocked });
	const next = movedCards(homeCards(), id, by);
	return next === null ? Promise.resolve({ ok: true }) : save(next);
}

/** Put a card back, at the place it was; for undoing a removal. */
export function restoreCard(card: HomeCard, index: number): Promise<PreferenceOutcome> {
	const cards = homeCards().filter((other) => other.id !== card.id);
	cards.splice(Math.min(index, cards.length), 0, card);
	return save(cards);
}

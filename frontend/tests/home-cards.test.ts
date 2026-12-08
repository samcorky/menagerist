import { describe, expect, it } from 'vitest';
import { cardQuery, cardsFromSetting, canMoveCard, movedCards } from '$lib/home-cards';

const id = '0a5f1a53-1d64-4a1e-9c6e-5a4f8a0a1111';

describe('cardsFromSetting', () => {
	it('reads nothing that is not a list as no cards', () => {
		expect(cardsFromSetting(undefined)).toEqual([]);
		expect(cardsFromSetting({ id })).toEqual([]);
	});

	it('reads a card with the server’s null keys dropped from its totals', () => {
		expect(
			cardsFromSetting([
				{
					id,
					title: 'Spend',
					collection: null,
					measures: [
						{ fn: 'sum', type: 'film', key: 'price', origin: null, by: 'type' },
						{ fn: 'count', type: null, key: null, origin: null, by: null }
					]
				}
			])
		).toEqual([
			{
				id,
				title: 'Spend',
				collection: null,
				measures: [{ fn: 'sum', type: 'film', key: 'price', by: 'type' }, { fn: 'count' }]
			}
		]);
	});

	it('keeps the collection a card looks at, and leaves out what is not a card', () => {
		const shelf = '7b1d2e44-0000-4000-8000-000000000001';

		expect(
			cardsFromSetting([
				{ id, title: 'Shelf', collection: shelf, measures: [] },
				{ id, title: '' },
				{ title: 'No id' },
				'card',
				null
			])
		).toEqual([{ id, title: 'Shelf', collection: shelf, measures: [] }]);
	});
});

describe('cardQuery', () => {
	it('looks at every item, or at one collection', () => {
		expect(cardQuery({ collection: null })).toEqual({ v: 1, where: null, sort: [] });
		expect(cardQuery({ collection: 'c1' })).toEqual({
			v: 1,
			where: { op: 'and', children: [{ kind: 'collection', mode: 'any', in: ['c1'] }] }
		});
	});
});

describe('moving a card', () => {
	const card = (n: number) => ({
		id: `id-${n}`,
		title: `Card ${n}`,
		collection: null,
		measures: []
	});
	const three = [card(1), card(2), card(3)];

	it('swaps a card with the one above or below it, leaving the rest as they were', () => {
		expect(movedCards(three, 'id-2', -1)?.map((c) => c.id)).toEqual(['id-2', 'id-1', 'id-3']);
		expect(movedCards(three, 'id-2', 1)?.map((c) => c.id)).toEqual(['id-1', 'id-3', 'id-2']);
	});

	it('does not change the list it was given', () => {
		movedCards(three, 'id-3', -1);
		expect(three.map((c) => c.id)).toEqual(['id-1', 'id-2', 'id-3']);
	});

	it('cannot move the first card up, the last down, or a card that is not there', () => {
		expect(movedCards(three, 'id-1', -1)).toBeNull();
		expect(movedCards(three, 'id-3', 1)).toBeNull();
		expect(movedCards(three, 'gone', 1)).toBeNull();
		expect(movedCards([card(1)], 'id-1', 1)).toBeNull();
	});

	it('says which ways a card can go', () => {
		expect(canMoveCard(three, 'id-1')).toEqual({ up: false, down: true });
		expect(canMoveCard(three, 'id-2')).toEqual({ up: true, down: true });
		expect(canMoveCard(three, 'id-3')).toEqual({ up: true, down: false });
		expect(canMoveCard([card(1)], 'id-1')).toEqual({ up: false, down: false });
	});
});

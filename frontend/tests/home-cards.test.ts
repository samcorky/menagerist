import { describe, expect, it } from 'vitest';
import { cardQuery, cardsFromSetting } from '$lib/home-cards';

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

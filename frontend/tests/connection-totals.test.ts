import { describe, expect, it } from 'vitest';
import { measuresFromSetting } from '$lib/home-totals';
import {
	describeTotal,
	groupOf,
	measureOf,
	splitLabel,
	totalKey,
	uniqueTotals,
	type Total
} from '$lib/totals';
import type { Catalogue } from '$lib/query/fields';

const paid: Total = { fn: 'sum', type: 'bought-from', key: 'paid' };
const emptyCatalogue = { fields: [], loaded: true } as unknown as Catalogue;

describe('totals of connections', () => {
	it('is not the same total as one over items', () => {
		const ofConnections: Total = { ...paid, on: 'connections' };
		expect(totalKey(ofConnections)).not.toBe(totalKey(paid));
		expect(uniqueTotals([paid, ofConnections])).toHaveLength(2);
	});

	it('is sent to the server as it is', () => {
		expect(measureOf({ fn: 'count', on: 'connections' })).toEqual({
			fn: 'count',
			on: 'connections'
		});
	});

	it('is kept when read from the Home setting, and nothing else is made of `on`', () => {
		expect(
			measuresFromSetting([
				{ fn: 'count', on: 'connections', type: null },
				{ fn: 'count', on: 'items' }
			])
		).toEqual([{ fn: 'count', on: 'connections' }, { fn: 'count' }]);
	});

	it('is described by what it counts', () => {
		expect(describeTotal({ fn: 'count', on: 'connections' }, emptyCatalogue)).toBe('Connections');
		expect(describeTotal({ fn: 'count' }, emptyCatalogue)).toBe('Items');
	});
});

describe('the Add a total menu', () => {
	const connections = {
		types: [{ slug: 'bought-from', label: 'Bought from', parent: null }],
		fields: [
			{
				type: 'bought-from',
				typeLabel: 'Bought from',
				key: 'paid',
				label: 'Paid',
				kind: 'number',
				prop: {},
				archived: false
			}
		]
	};

	it('offers a connection type’s fields and a count, only once they are known', async () => {
		const { totalChoices } = await import('$lib/totals');
		const without = totalChoices({ types: [], fields: [] } as unknown as Catalogue);
		expect(without.map((c) => c.value)).toEqual(['items']);

		const choices = totalChoices({ types: [], fields: [], connections } as unknown as Catalogue);
		expect(choices.map((c) => c.value)).toEqual([
			'connections:bought-from/paid',
			'connections',
			'items'
		]);
		expect(choices[0].field).toEqual({ type: 'bought-from', key: 'paid', on: 'connections' });
	});

	it('names such a total after the connection', () => {
		const catalogue = { types: [], fields: [], connections } as unknown as Catalogue;
		expect(describeTotal({ ...paid, on: 'connections' }, catalogue)).toBe(
			'Total paid on connections'
		);
	});
});

describe('splitting a total of connections', () => {
	it('is asked for by grouping the items at its ends, like any other split', () => {
		const total = {
			fn: 'sum',
			type: 'bought-from',
			key: 'paid',
			on: 'connections',
			by: 'type'
		} as const;

		expect(groupOf(total)).toEqual({ by: 'type' });
		expect(measureOf(total)).toEqual({
			fn: 'sum',
			type: 'bought-from',
			key: 'paid',
			on: 'connections'
		});
	});

	it('can be split by the connection type, which items cannot', () => {
		const count = { fn: 'count', on: 'connections', by: 'connection' } as const;

		expect(groupOf(count)).toEqual({ by: 'connection' });
		expect(measureOf(count)).toEqual({ fn: 'count', on: 'connections' });
		expect(splitLabel('connection')).toBe('Connection type');
	});
});

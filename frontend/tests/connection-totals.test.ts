import { describe, expect, it } from 'vitest';
import { measuresFromSetting } from '$lib/home-totals';
import { describeTotal, measureOf, totalKey, uniqueTotals, type Total } from '$lib/totals';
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

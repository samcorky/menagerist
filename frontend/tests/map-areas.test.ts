// The areas a search names, and the box the map moves to for them.
import { describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getArea: vi.fn() }));
vi.mock('$lib/api/client', () => api);

import { areasIn, outlinesBox } from '$lib/field-types/location/map-areas';
import { savedAreas } from '$lib/saved-areas.svelte';
import type { Condition, Query } from '$lib/query/types';

const A = '0193e3a1-7c2a-7000-8000-00000000000a';
const B = '0193e3a1-7c2a-7000-8000-00000000000b';
const inside = (area: string): Condition => ({
	kind: 'field',
	field_kind: 'location',
	key: 'spot',
	op: 'in_area',
	value: { area }
});

describe('the areas a query names', () => {
	it('are found in every group, once each', () => {
		const query: Query = {
			v: 1,
			where: {
				op: 'and',
				children: [inside(A), { op: 'or', children: [inside(B), inside(A)] }]
			},
			sort: []
		};

		expect(areasIn(query)).toEqual([A, B]);
		expect(areasIn({ v: 1 } as Query)).toEqual([]);
	});

	it('have a box round all their corners', () => {
		const areas = [
			{
				id: A,
				name: 'a',
				outline: [
					[
						[
							[-2, 50],
							[0, 51]
						]
					]
				] as [number, number][][][]
			},
			{ id: B, name: 'b', outline: [[[[1, 49]]]] as [number, number][][][] }
		];

		expect(outlinesBox(areas)).toEqual({ south: 49, west: -2, north: 51, east: 1 });
		expect(outlinesBox([])).toBeNull();
	});
});

describe('an area outline', () => {
	it('is read once, and again after a failure', async () => {
		savedAreas.reset();
		api.getArea.mockRejectedValueOnce(new Error('offline'));
		api.getArea.mockResolvedValueOnce({ error: {} });
		api.getArea.mockResolvedValue({ data: { id: A, name: 'a', outline: [] } });

		expect(await savedAreas.outline(A)).toBeNull();
		expect(await savedAreas.outline(A)).toBeNull();
		expect((await savedAreas.outline(A))?.name).toBe('a');
		await savedAreas.outline(A);

		expect(api.getArea).toHaveBeenCalledTimes(3);
	});
});

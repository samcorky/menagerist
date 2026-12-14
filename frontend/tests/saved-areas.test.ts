// Saved areas: how a condition naming one reads, and how a found area is kept.
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
	listAreas: vi.fn(),
	createArea: vi.fn(),
	deleteArea: vi.fn(),
	renameArea: vi.fn(),
	lookUpAreas: vi.fn()
}));
vi.mock('$lib/api/client', () => api);

import { savedAreas } from '$lib/saved-areas.svelte';
import { decodeQuery, encodeQuery } from '$lib/query/codec';
import { describeCondition, type SummaryLookup } from '$lib/query/summary';
import { valueShape } from '$lib/query/builder';
import type { Condition, Query } from '$lib/query/types';

const ID = '0193e3a1-7c2a-7000-8000-000000000002';
const OUTLINE = [
	[
		[
			[0, 0],
			[1, 0],
			[1, 1],
			[0, 0]
		] as [number, number][]
	]
];
const inArea: Condition = {
	kind: 'field',
	field_kind: 'location',
	key: 'spot',
	op: 'in_area',
	value: { area: ID }
};
const lookup = (areaName: SummaryLookup['areaName']): SummaryLookup => ({
	areaName,
	typeLabel: (slug) => slug,
	fieldLabel: (_type, key) => key,
	itemFieldLabel: (_kind, key) => key
});

beforeEach(() => {
	savedAreas.reset();
	vi.resetAllMocks();
	api.listAreas.mockResolvedValue({ data: [{ id: ID, name: 'New Forest' }] });
});

describe('an area condition', () => {
	it('takes an area picker and survives the address bar', () => {
		const query: Query = { v: 1, where: { op: 'and', children: [inArea] }, sort: [] };

		expect(valueShape('location', 'in_area')).toBe('area');
		expect(decodeQuery(encodeQuery(query))?.where?.children).toEqual([inArea]);
	});

	it.each([
		['New Forest', 'is in the area New Forest'],
		[null, 'is in the area a deleted area'],
		[undefined, 'is in the area …']
	])('reads with the area named %s', (name, words) => {
		expect(
			describeCondition(
				inArea,
				lookup(() => name)
			)
		).toContain(words);
	});
});

describe('saved areas', () => {
	it('knows a name once read, and that a missing one is gone', async () => {
		expect(savedAreas.nameOf(ID)).toBeUndefined();
		await savedAreas.load();

		expect(savedAreas.nameOf(ID)).toBe('New Forest');
		expect(savedAreas.nameOf('other')).toBeNull();
		expect(api.listAreas).toHaveBeenCalledTimes(1);
	});

	it('reads again after a failed read', async () => {
		api.listAreas.mockRejectedValueOnce(new Error('offline'));
		await savedAreas.load();
		await savedAreas.load();

		expect(savedAreas.nameOf(ID)).toBe('New Forest');
	});

	it('uses the area already saved under a found name', async () => {
		const kept = await savedAreas.keep({ label: 'New Forest', outline: OUTLINE });

		expect(kept).toEqual({ id: ID });
		expect(api.createArea).not.toHaveBeenCalled();
	});

	it('saves a new one, and says why when it cannot', async () => {
		api.createArea.mockResolvedValueOnce({ data: { id: 'b', name: 'Ashdown' } });
		expect(await savedAreas.keep({ label: 'Ashdown', outline: OUTLINE })).toEqual({ id: 'b' });
		expect(savedAreas.areas?.map((area) => area.name)).toEqual(['Ashdown', 'New Forest']);

		api.createArea.mockResolvedValueOnce({ error: { detail: 'Too many.' } });
		expect(await savedAreas.keep({ label: 'Moor', outline: OUTLINE })).toBe('Too many.');
	});

	it('gives the areas found, or why there are none', async () => {
		api.lookUpAreas.mockResolvedValueOnce({ data: { areas: [] } });
		expect(await savedAreas.find('x')).toEqual([]);
		expect(api.lookUpAreas).toHaveBeenCalledWith({ body: { text: 'x' } });
		api.lookUpAreas.mockRejectedValueOnce(new Error('offline'));
		expect(await savedAreas.find('x')).toContain('did not answer');
	});

	it('renames one in place, keeping the list in order, or says why not', async () => {
		api.listAreas.mockResolvedValue({
			data: [
				{ id: 'a', name: 'Ashdown' },
				{ id: ID, name: 'New Forest' }
			]
		});
		await savedAreas.load();
		api.renameArea.mockResolvedValueOnce({ data: { id: 'a', name: 'Wyre' } });

		expect(await savedAreas.rename('a', 'Wyre')).toBeNull();
		expect(savedAreas.areas?.map((area) => area.name)).toEqual(['New Forest', 'Wyre']);
		expect(api.renameArea).toHaveBeenCalledWith({ path: { area_id: 'a' }, body: { name: 'Wyre' } });

		api.renameArea.mockResolvedValueOnce({ error: { detail: 'Not found.' } });
		expect(await savedAreas.rename('a', 'Exmoor')).toBe('Not found.');
		api.renameArea.mockRejectedValueOnce(new Error('offline'));
		expect(await savedAreas.rename('a', 'Exmoor')).toContain('could not be renamed');
		expect(savedAreas.nameOf('a')).toBe('Wyre');
	});

	it('forgets a deleted one, and keeps it when deleting fails', async () => {
		await savedAreas.load();
		api.deleteArea.mockResolvedValueOnce({ error: {} });
		expect(await savedAreas.remove(ID)).toBe(false);
		expect(savedAreas.nameOf(ID)).toBe('New Forest');

		api.deleteArea.mockResolvedValueOnce({});
		expect(await savedAreas.remove(ID)).toBe(true);
		expect(savedAreas.nameOf(ID)).toBeNull();
	});
});

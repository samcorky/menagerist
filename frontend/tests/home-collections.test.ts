import { beforeEach, describe, expect, it, vi } from 'vitest';

const { prefs, offline } = vi.hoisted(() => ({
	prefs: { values: {} as Record<string, unknown>, save: vi.fn() },
	offline: { offline: false }
}));
vi.mock('$lib/preferences.svelte', () => ({
	OFFLINE_PREFERENCES: 'offline reason',
	preferences: { value: (key: string) => prefs.values[key], save: prefs.save }
}));
vi.mock('$lib/offline.svelte', () => ({ offlineController: offline }));

import {
	HOME_FULL,
	MAX_HOME_COLLECTIONS,
	chosenCollections,
	favouriteCollections,
	homeCollectionIds,
	homeCollectionQuery,
	homeToggleBlocked,
	moveHomeCollection,
	movedIds,
	toggleHomeCollection
} from '$lib/home-collections';

beforeEach(() => {
	prefs.values = {};
	prefs.save.mockReset().mockResolvedValue({ ok: true });
	offline.offline = false;
});

describe('collections chosen for Home', () => {
	it("reads the person's setting, empty until it is known", () => {
		expect(homeCollectionIds()).toEqual([]);
		prefs.values['home.collections'] = ['a', 'b'];
		expect(homeCollectionIds()).toEqual(['a', 'b']);
	});

	it('adds a collection last and takes it off again, saving the whole list', async () => {
		prefs.values['home.collections'] = ['a'];

		await toggleHomeCollection('b');
		expect(prefs.save).toHaveBeenLastCalledWith('home.collections', ['a', 'b']);

		await toggleHomeCollection('a');
		expect(prefs.save).toHaveBeenLastCalledWith('home.collections', []);
	});

	it("passes on the store's answer, so a failed save is reported", async () => {
		prefs.save.mockResolvedValue({ ok: false, message: 'Could not save' });

		expect(await toggleHomeCollection('a')).toEqual({ ok: false, message: 'Could not save' });
	});

	it('is refused offline, with the reason, without saving', async () => {
		offline.offline = true;

		expect(homeToggleBlocked('a')).toBe('offline reason');
		expect(await toggleHomeCollection('a')).toEqual({ ok: false, message: 'offline reason' });
		expect(prefs.save).not.toHaveBeenCalled();
	});

	it('refuses another collection when Home is full, but still takes one off', async () => {
		const full = Array.from({ length: MAX_HOME_COLLECTIONS }, (_, i) => `id-${i}`);
		prefs.values['home.collections'] = full;

		expect(homeToggleBlocked('another')).toBe(HOME_FULL);
		expect(await toggleHomeCollection('another')).toEqual({ ok: false, message: HOME_FULL });
		expect(homeToggleBlocked('id-0')).toBeNull();
		await toggleHomeCollection('id-0');
		expect(prefs.save).toHaveBeenLastCalledWith('home.collections', full.slice(1));
	});

	it('keeps the chosen order and skips collections that no longer exist', () => {
		const shelves = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
		expect(chosenCollections(['c', 'gone', 'a'], shelves)).toEqual([{ id: 'c' }, { id: 'a' }]);
	});

	it('asks for the newest items of the collection, whatever its kind', () => {
		expect(homeCollectionQuery('a')).toEqual({
			v: 1,
			where: { op: 'and', children: [{ kind: 'collection', mode: 'any', in: ['a'] }] },
			sort: [{ by: 'created', dir: 'desc' }]
		});
	});
});

describe('movedIds', () => {
	it('swaps a collection with the one shown beside it', () => {
		expect(movedIds(['a', 'b', 'c'], ['a', 'b', 'c'], 'b', 'up')).toEqual(['b', 'a', 'c']);
		expect(movedIds(['a', 'b', 'c'], ['a', 'b', 'c'], 'b', 'down')).toEqual(['a', 'c', 'b']);
	});

	it('cannot move past either end, or move one that is not shown', () => {
		expect(movedIds(['a', 'b'], ['a', 'b'], 'a', 'up')).toBeNull();
		expect(movedIds(['a', 'b'], ['a', 'b'], 'b', 'down')).toBeNull();
		expect(movedIds(['a', 'b'], ['a', 'b'], 'x', 'up')).toBeNull();
	});

	it('steps over a saved id that is not shown, which keeps its place', () => {
		expect(movedIds(['a', 'gone', 'b'], ['a', 'b'], 'b', 'up')).toEqual(['b', 'gone', 'a']);
	});
});

describe('moveHomeCollection', () => {
	it('saves the new order', async () => {
		prefs.values['home.collections'] = ['a', 'b'];
		await moveHomeCollection('b', ['a', 'b'], 'up');
		expect(prefs.save).toHaveBeenCalledWith('home.collections', ['b', 'a']);
	});

	it('saves nothing when it cannot move', async () => {
		prefs.values['home.collections'] = ['a', 'b'];
		expect(await moveHomeCollection('a', ['a', 'b'], 'up')).toEqual({ ok: true });
		expect(prefs.save).not.toHaveBeenCalled();
	});

	it('says why when offline', async () => {
		offline.offline = true;
		prefs.values['home.collections'] = ['a', 'b'];
		expect(await moveHomeCollection('b', ['a', 'b'], 'up')).toEqual({
			ok: false,
			message: 'offline reason'
		});
		expect(prefs.save).not.toHaveBeenCalled();
	});
});

describe('favouriteCollections', () => {
	it('keeps only the favourites, by name', () => {
		const all = [
			{ name: 'zebra', favourite: true },
			{ name: 'Plain', favourite: false },
			{ name: 'Apple', favourite: true }
		];
		expect(favouriteCollections(all).map((c) => c.name)).toEqual(['Apple', 'zebra']);
	});

	it('is empty when none is a favourite, so Home shows no box', () => {
		expect(favouriteCollections([{ name: 'a', favourite: false }])).toEqual([]);
	});
});

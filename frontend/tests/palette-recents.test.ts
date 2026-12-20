import { afterEach, describe, expect, it, vi } from 'vitest';
import { memory } from '../src/lib/memory.svelte';
import {
	clearRecents,
	recentOpened,
	recentSearches,
	rememberOpened,
	rememberSearch
} from '../src/lib/palette-recents';

const row = (value: Record<string, string>, key = 'k') => ({
	key,
	value,
	at: '2026-12-20T10:00:00Z',
	removed: false
});

afterEach(() => vi.restoreAllMocks());

describe('recent searches and opened results', () => {
	it('remembers a search under its lower-case text, so a repeat moves up', () => {
		const remember = vi.spyOn(memory, 'remember').mockImplementation(() => {});
		rememberSearch('  Dune ');
		rememberSearch('   ');
		expect(remember).toHaveBeenCalledTimes(1);
		expect(remember).toHaveBeenCalledWith('palette.searches', 'dune', { text: 'Dune' });
	});

	it('remembers an opened result once per kind and reference', () => {
		const remember = vi.spyOn(memory, 'remember').mockImplementation(() => {});
		rememberOpened({ kind: 'item', ref: 'a', title: 'A', type: 'books' });
		rememberOpened({ kind: 'collection', ref: 'c', title: 'Shelf', slug: 'shelf' });
		expect(remember.mock.calls).toEqual([
			['palette.opened', 'item:a', { kind: 'item', ref: 'a', title: 'A', type: 'books' }],
			[
				'palette.opened',
				'collection:c',
				{ kind: 'collection', ref: 'c', title: 'Shelf', slug: 'shelf' }
			]
		]);
	});

	it('reads the lists back, leaving out an entry that is not a result', () => {
		vi.spyOn(memory, 'entries').mockImplementation((list) =>
			list === 'palette.searches'
				? [row({ text: 'Dune' }), row({})]
				: [
						row({ kind: 'item', ref: 'a', title: 'A', type: 'books' }),
						row({ kind: 'page', ref: 'p', title: 'P' }),
						row({ kind: 'collection', ref: 'c', title: 'Shelf', slug: 'shelf' })
					]
		);
		expect(recentSearches()).toEqual(['Dune']);
		expect(recentOpened()).toEqual([
			{ kind: 'item', ref: 'a', title: 'A', type: 'books' },
			{ kind: 'collection', ref: 'c', title: 'Shelf', slug: 'shelf' }
		]);
	});

	it('clears both lists', () => {
		const forgetAll = vi.spyOn(memory, 'forgetAll').mockImplementation(() => {});
		clearRecents();
		expect(forgetAll.mock.calls).toEqual([['palette.searches'], ['palette.opened']]);
	});
});

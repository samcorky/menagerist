import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
	RECENT_LIMIT,
	clearRecents,
	readRecents,
	rememberOpened,
	rememberSearch
} from '../src/lib/palette-recents';

function stubStorage() {
	const store = new Map<string, string>();
	vi.stubGlobal('localStorage', {
		getItem: (k: string) => store.get(k) ?? null,
		setItem: (k: string, v: string) => void store.set(k, v),
		removeItem: (k: string) => void store.delete(k)
	});
	return store;
}

describe('recent searches and opened results', () => {
	beforeEach(() => {
		stubStorage();
	});

	it('keeps the newest search first and moves a repeat up, ignoring case and blanks', () => {
		rememberSearch('u1', 'Dune');
		rememberSearch('u1', 'Alien');
		rememberSearch('u1', '   ');
		rememberSearch('u1', 'dune');
		expect(readRecents('u1').searches).toEqual(['dune', 'Alien']);
	});

	it('keeps only the newest few', () => {
		for (let i = 0; i < RECENT_LIMIT + 3; i++) rememberSearch('u1', `q${i}`);
		const { searches } = readRecents('u1');
		expect(searches).toHaveLength(RECENT_LIMIT);
		expect(searches[0]).toBe(`q${RECENT_LIMIT + 2}`);
	});

	it('lists an opened result once, newest first, by kind and reference', () => {
		rememberOpened('u1', { kind: 'item', ref: 'a', title: 'A' });
		rememberOpened('u1', { kind: 'collection', ref: 'a', title: 'Shelf', slug: 'shelf' });
		rememberOpened('u1', { kind: 'item', ref: 'a', title: 'A renamed' });
		expect(readRecents('u1').opened.map((o) => [o.kind, o.title])).toEqual([
			['item', 'A renamed'],
			['collection', 'Shelf']
		]);
	});

	it('is kept apart for each person and clears for one', () => {
		rememberSearch('u1', 'one');
		rememberSearch('u2', 'two');
		expect(clearRecents('u1')).toEqual({ searches: [], opened: [] });
		expect(readRecents('u1').searches).toEqual([]);
		expect(readRecents('u2').searches).toEqual(['two']);
	});

	it('remembers nothing without a signed-in person', () => {
		expect(rememberSearch(undefined, 'x')).toEqual({ searches: [], opened: [] });
		expect(rememberOpened(undefined, { kind: 'item', ref: 'a', title: 'A' }).opened).toEqual([]);
		expect(clearRecents(undefined)).toEqual({ searches: [], opened: [] });
	});

	it('shrugs off damaged or missing storage', () => {
		const store = stubStorage();
		store.set(
			'menagerist:palette-recents:u1',
			JSON.stringify({
				searches: ['ok', 4],
				opened: [{ kind: 'item' }, { kind: 'item', ref: 'a', title: 'A' }]
			})
		);
		expect(readRecents('u1')).toEqual({
			searches: ['ok'],
			opened: [{ kind: 'item', ref: 'a', title: 'A' }]
		});
		store.set('menagerist:palette-recents:u1', 'not json');
		expect(readRecents('u1')).toEqual({ searches: [], opened: [] });
		vi.stubGlobal('localStorage', {
			getItem: () => {
				throw new Error('blocked');
			},
			setItem: () => {
				throw new Error('blocked');
			},
			removeItem: () => {
				throw new Error('blocked');
			}
		});
		expect(readRecents('u1')).toEqual({ searches: [], opened: [] });
		expect(rememberSearch('u1', 'x').searches).toEqual(['x']);
		expect(clearRecents('u1')).toEqual({ searches: [], opened: [] });
	});
});

import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TYPE_ICONS } from '$lib/type-icons';
import {
	MAX_MORE_ICONS,
	isIconName,
	NEEDS_ALL_ICONS_KEY,
	loadAllIcons,
	prefetchAllIcons,
	rememberNeedingAllIcons,
	searchAllIcons,
	type IconData
} from '$lib/all-icons';

const drawing = (name: string): IconData => ({ name, size: 24, node: [] });
const ALL = Object.fromEntries(
	['wine', 'wine-off', 'film', 'arrow-up-right', 'arrow-down'].map((n) => [n, drawing(n)])
);

describe('searchAllIcons', () => {
	it('finds icons whose name has a word starting with every word typed', () => {
		expect(searchAllIcons(ALL, 'arrow up', () => false)).toEqual(['arrow-up-right']);
		expect(searchAllIcons(ALL, 'wi', () => false)).toEqual(['wine', 'wine-off']);
	});

	it('leaves out the icons already listed', () => {
		expect(searchAllIcons(ALL, 'wine', (name) => name === 'wine')).toEqual(['wine-off']);
	});

	it('finds nothing for a blank search, and caps a broad one', () => {
		expect(searchAllIcons(ALL, '  ', () => false)).toEqual([]);
		const many = Object.fromEntries(
			Array.from({ length: MAX_MORE_ICONS + 20 }, (_, n) => [`a-${n}`, drawing(`a-${n}`)])
		);
		expect(searchAllIcons(many, 'a', () => false)).toHaveLength(MAX_MORE_ICONS);
	});
});

describe('isIconName', () => {
	it('accepts the names the server accepts', () => {
		expect(isIconName('arrow-up-right')).toBe(true);
		expect(isIconName('Film')).toBe(false);
		expect(isIconName('a'.repeat(65))).toBe(false);
		expect(isIconName('')).toBe(false);
	});
});

// The first load compiles every icon module, which takes a while.
describe('the full icon set', { timeout: 120_000 }, () => {
	it('holds every curated icon and many more, each with a drawing', async () => {
		const all = await loadAllIcons();
		expect(Object.keys(all).length).toBeGreaterThan(1500);
		// A renamed icon stays curated through Lucide's alias module, which has no drawing of its own.
		const alias = (name: string) =>
			existsSync(join(process.cwd(), 'node_modules/@lucide/svelte/dist/icons', `${name}.js`));
		expect(Object.keys(TYPE_ICONS).filter((name) => !(name in all) && !alias(name))).toEqual([]);
		expect(all['wine-off'].node.length).toBeGreaterThan(0);
	});

	it('is fetched once', async () => {
		expect(await loadAllIcons()).toBe(await loadAllIcons());
	});
});

describe('prefetching the full icon set for people who use it', () => {
	const store = new Map<string, string>();

	beforeEach(() => {
		store.clear();
		vi.stubGlobal('localStorage', {
			getItem: (key: string) => store.get(key) ?? null,
			setItem: (key: string, value: string) => void store.set(key, value)
		});
	});
	afterEach(() => vi.unstubAllGlobals());

	it('remembers, once, that an icon outside the curated set was needed', () => {
		expect(store.has(NEEDS_ALL_ICONS_KEY)).toBe(false);
		rememberNeedingAllIcons();
		rememberNeedingAllIcons();
		expect(store.get(NEEDS_ALL_ICONS_KEY)).toBe('1');
	});

	it('prefetches when idle for a person who has needed it, and for nobody else', () => {
		const idle = vi.fn((run: () => void) => run());
		const load = vi.fn(() => Promise.resolve({}));

		prefetchAllIcons(idle, load);
		expect(idle).not.toHaveBeenCalled();
		expect(load).not.toHaveBeenCalled();

		rememberNeedingAllIcons();
		prefetchAllIcons(idle, load);
		expect(idle).toHaveBeenCalledTimes(1);
		expect(load).toHaveBeenCalledTimes(1);
	});

	it('does nothing, without failing, where storage is not available', () => {
		vi.stubGlobal('localStorage', {
			getItem: () => {
				throw new Error('blocked');
			},
			setItem: () => {
				throw new Error('blocked');
			}
		});
		expect(() => rememberNeedingAllIcons()).not.toThrow();
		const load = vi.fn(() => Promise.resolve({}));
		expect(() => prefetchAllIcons((run) => run(), load)).not.toThrow();
		expect(load).not.toHaveBeenCalled();
	});

	it('leaves a failed prefetch for the next time, quietly', async () => {
		rememberNeedingAllIcons();
		const load = vi.fn(() => Promise.reject(new Error('offline')));
		expect(() => prefetchAllIcons((run) => run(), load)).not.toThrow();
		await Promise.resolve();
	});
});

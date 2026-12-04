import { describe, expect, it } from 'vitest';
import { gatherIds } from '$lib/gather-ids';

const pages =
	(...all: string[][]) =>
	async (after?: string) => {
		const index = after ? Number(after) : 0;
		return { ids: all[index], cursor: index + 1 < all.length ? String(index + 1) : null };
	};

describe('gatherIds', () => {
	it('follows every page, keeping each id once', async () => {
		expect(await gatherIds(pages(['a', 'b'], ['b', 'c']))).toEqual({
			ids: ['a', 'b', 'c'],
			more: false
		});
	});

	it('stops at the most a run takes, and says there are more', async () => {
		expect(await gatherIds(pages(['a', 'b'], ['c', 'd'], ['e']), 3)).toEqual({
			ids: ['a', 'b', 'c'],
			more: true
		});
		expect(await gatherIds(pages(['a', 'b']), 2)).toEqual({ ids: ['a', 'b'], more: false });
	});

	it('gives nothing for an empty set', async () => {
		expect(await gatherIds(pages([]))).toEqual({ ids: [], more: false });
	});
});

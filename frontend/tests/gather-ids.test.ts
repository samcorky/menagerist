import { describe, expect, it, vi } from 'vitest';
import { filteredIds, gatherIds, MOST_IN_A_RUN } from '$lib/gather-ids';
import { loadItemsPage } from '$lib/query/items-page';

vi.mock('$lib/query/items-page', () => ({ loadItemsPage: vi.fn() }));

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

describe('gatherIds without a limit', () => {
	it('reads past the most a run takes, as an export does', async () => {
		const many = Array.from({ length: MOST_IN_A_RUN + 50 }, (_, n) => `i${n}`);
		const found = await gatherIds(pages(many.slice(0, 600), many.slice(600)), Infinity);
		expect(found.ids).toHaveLength(MOST_IN_A_RUN + 50);
		expect(found.more).toBe(false);
	});
});

describe('filteredIds', () => {
	const basics = { type: null, q: 'blue' };
	const filter = { all: [] } as never;
	const item = (id: string) => ({ id }) as never;

	it('pages the list with the filter, and hands on the cursor', async () => {
		vi.mocked(loadItemsPage).mockResolvedValueOnce({
			status: 'ok',
			items: [item('a'), item('b')],
			hasMore: true,
			cursor: 'next',
			total: null,
			totalCapped: false,
			warnings: [],
			prefix: []
		});
		expect(await filteredIds(filter, basics)('c0')).toEqual({ ids: ['a', 'b'], cursor: 'next' });
		expect(loadItemsPage).toHaveBeenCalledWith({ filter, basics, cursor: 'c0', limit: 100 });
	});

	it('fails when the list cannot be read', async () => {
		vi.mocked(loadItemsPage).mockResolvedValueOnce({ status: 'too-many' });
		await expect(filteredIds(filter, basics)()).rejects.toThrow('could not be read');
	});
});

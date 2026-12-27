import { beforeEach, describe, expect, it, vi } from 'vitest';

const { createCollection, updateCollection, searchNodes, countCollectionItems } = vi.hoisted(
	() => ({
		createCollection: vi.fn(),
		updateCollection: vi.fn(),
		searchNodes: vi.fn(),
		countCollectionItems: vi.fn()
	})
);
vi.mock('$lib/api/client', () => ({
	createCollection,
	updateCollection,
	searchNodes,
	countCollectionItems
}));

import {
	EXACT_COUNT_ERROR,
	canCreateSmart,
	ExactCountError,
	SmartCollectionError,
	countLabel,
	connectionCollectionAddress,
	describeCollectionCount,
	isConnections,
	describeSaveError,
	fetchExactCount,
	isSmart,
	manualCollections,
	loadSmartCollection,
	saveSmartCollection,
	smartCollectionSummary,
	updateDefinition,
	nothingToAddTo
} from '$lib/smart-collections';
import { MAX_COLLECTION_NAME_LENGTH, validateCollectionName } from '$lib/collections';
import { emptyQuery } from '$lib/query/tree';
import type { Query } from '$lib/query/types';

const query: Query = {
	v: 1,
	where: { op: 'and', children: [{ kind: 'favourite', value: true }] },
	sort: [{ by: 'name', dir: 'asc' }]
};
const lookup = { typeLabel: (s: string) => s, fieldLabel: (_t: string, k: string) => k };
const collection = (over: Record<string, unknown> = {}) =>
	({
		id: 'c1',
		name: 'Faves',
		kind: 'dynamic',
		definition: query,
		item_count: 2,
		item_count_capped: false,
		warnings: [],
		...over
	}) as never;

beforeEach(() => vi.resetAllMocks());

async function failure(promise: Promise<unknown>): Promise<SmartCollectionError> {
	try {
		await promise;
	} catch (e) {
		expect(e).toBeInstanceOf(SmartCollectionError);
		return e as SmartCollectionError;
	}
	throw new Error('expected a rejection');
}

describe('saveSmartCollection', () => {
	it('creates with the definition and returns the collection', async () => {
		createCollection.mockResolvedValue({ data: { id: 'c1' } });
		expect(await saveSmartCollection('  Faves ', query)).toEqual({ id: 'c1' });
		expect(createCollection).toHaveBeenCalledWith({ body: { name: 'Faves', definition: query } });
	});

	it('sends a trimmed description and leaves a blank one out', async () => {
		createCollection.mockResolvedValue({ data: { id: 'c1' } });
		await saveSmartCollection('Faves', query, '  Mine ');
		expect(createCollection).toHaveBeenLastCalledWith({
			body: { name: 'Faves', definition: query, description: 'Mine' }
		});
		await saveSmartCollection('Faves', query, '   ');
		expect(createCollection.mock.calls.at(-1)?.[0].body).not.toHaveProperty('description');
	});

	it('surfaces a 400 with its path and message', async () => {
		createCollection.mockResolvedValue({
			error: { detail: 'where.children[1]: That value is not valid' },
			response: { status: 400 }
		});
		const e = await failure(saveSmartCollection('Faves', query));
		expect(e.status).toBe(400);
		expect(e.path).toBe('where.children[1]');
		expect(e.target).toEqual({ where: [1] });
		expect(e.message).toBe('That value is not valid');
	});

	it('keeps a 400 without a path as a plain message', async () => {
		createCollection.mockResolvedValue({
			error: { detail: 'Name is required' },
			response: { status: 400 }
		});
		const e = await failure(saveSmartCollection('', query));
		expect(e.path).toBeNull();
		expect(e.message).toBe('Name is required');
	});

	it('does not leak server text for a 500', async () => {
		createCollection.mockResolvedValue({ error: { detail: 'boom' }, response: { status: 500 } });
		const e = await failure(saveSmartCollection('Faves', query));
		expect(e.status).toBe(500);
		expect(e.path).toBeNull();
		expect(e.message).toBe("Couldn't save the smart collection. Try again.");
	});

	it('reports offline and a thrown request as no status', async () => {
		createCollection.mockResolvedValueOnce({ error: {} });
		expect((await failure(saveSmartCollection('x', query))).status).toBeNull();
		createCollection.mockRejectedValueOnce(new Error('offline'));
		expect((await failure(saveSmartCollection('x', query))).status).toBeNull();
	});

	it('treats a response with no data as a failure', async () => {
		createCollection.mockResolvedValue({ response: { status: 200 } });
		expect((await failure(saveSmartCollection('x', query))).status).toBe(200);
	});
});

describe('canCreateSmart', () => {
	it('refuses a blank or over-long name before looking at conditions', () => {
		expect(canCreateSmart('  ', emptyQuery())).toBe(validateCollectionName('  '));
		expect(canCreateSmart('x'.repeat(MAX_COLLECTION_NAME_LENGTH + 1), query)).toBe(
			validateCollectionName('x'.repeat(MAX_COLLECTION_NAME_LENGTH + 1))
		);
		expect(canCreateSmart('', query)).not.toBeNull();
	});

	it('asks for a condition when there are none', () => {
		expect(canCreateSmart('Cheap parts', emptyQuery())).toBe('Add at least one condition.');
		expect(
			canCreateSmart('Cheap parts', { ...emptyQuery(), where: { op: 'and', children: [] } })
		).toBe('Add at least one condition.');
	});

	it('allows a named collection with a condition', () => {
		expect(canCreateSmart('Cheap parts', query)).toBeNull();
	});
});

describe('updateDefinition', () => {
	it('patches the definition', async () => {
		updateCollection.mockResolvedValue({ data: { id: 'c1' } });
		expect(await updateDefinition('c1', query)).toEqual({ id: 'c1' });
		expect(updateCollection).toHaveBeenCalledWith({
			path: { collection_id: 'c1' },
			body: { definition: query }
		});
	});

	it('explains a 412 as a change made elsewhere', async () => {
		updateCollection.mockResolvedValue({ error: { detail: 'x' }, response: { status: 412 } });
		const e = await failure(updateDefinition('c1', query));
		expect(e.status).toBe(412);
		expect(e.message).toBe(
			'This collection was changed elsewhere. Reload to see the latest conditions.'
		);
	});

	it('surfaces a 409 and a 400 with a sort path', async () => {
		updateCollection.mockResolvedValueOnce({ error: { detail: 'x' }, response: { status: 409 } });
		expect((await failure(updateDefinition('c1', query))).status).toBe(409);
		updateCollection.mockResolvedValueOnce({
			error: { detail: 'sort[0]: Unknown field' },
			response: { status: 400 }
		});
		const e = await failure(updateDefinition('c1', query));
		expect(e.target).toEqual({ sort: 0 });
	});
});

describe('isSmart', () => {
	it('is true only for the dynamic kind', () => {
		expect(isSmart(collection())).toBe(true);
		expect(isSmart(collection({ kind: 'manual', definition: null }))).toBe(false);
	});
});

describe('countLabel', () => {
	it.each([
		[0, false, '0'],
		[12, false, '12'],
		[1000, true, '1,000+'],
		[1234, false, '1,234']
	])('%s capped=%s', (count, capped, expected) => {
		expect(countLabel(count, capped)).toBe(expected);
	});
});

describe('smartCollectionSummary', () => {
	it('gives the same chip texts as the builder', () => {
		const summary = smartCollectionSummary(query, lookup);
		expect(summary?.lead).toBeNull();
		expect(summary?.chips.map((c) => c.text)).toEqual(['Is a favourite']);
	});

	it('marks chips the server warned about', () => {
		const summary = smartCollectionSummary(query, lookup, [
			{ path: 'where.children[0]', message: 'gone' }
		]);
		expect(summary?.chips[0].warning).toBe(true);
	});

	it('has no chips for a smart collection without conditions', () => {
		expect(smartCollectionSummary(emptyQuery(), lookup)?.chips).toEqual([]);
	});

	it('is null for a definition the decoder rejects', () => {
		expect(smartCollectionSummary({ v: 2 }, lookup)).toBeNull();
		expect(smartCollectionSummary(null, lookup)).toBeNull();
	});
});

describe('loadSmartCollection', () => {
	const page = (over: Record<string, unknown> = {}) => ({
		data: {
			items: [{ id: 'n1' }],
			total: 1,
			total_capped: false,
			next_cursor: null,
			warnings: [],
			...over
		}
	});

	it('runs the saved query with its sort and returns the page', async () => {
		searchNodes.mockResolvedValue(page({ next_cursor: 'abc' }));
		const result = await loadSmartCollection(collection(), { cursor: 'prev', limit: 10 });
		expect(searchNodes).toHaveBeenCalledWith({ body: { query, limit: 10, cursor: 'prev' } });
		expect(result).toEqual({
			query,
			items: [{ id: 'n1' }],
			total: 1,
			totalCapped: false,
			nextCursor: 'abc',
			warnings: [],
			searchWarnings: [],
			tooLarge: false
		});
	});

	describe('with an order for this view', () => {
		it('sends that order in place of the saved one, without changing the saved query', async () => {
			searchNodes.mockResolvedValue(page());
			const result = await loadSmartCollection(collection(), {
				limit: 10,
				sort: [{ by: 'name', dir: 'desc' }]
			});
			expect(searchNodes).toHaveBeenCalledWith({
				body: { query: { ...query, sort: [{ by: 'name', dir: 'desc' }] }, limit: 10, cursor: null }
			});
			expect(result.query).toEqual(query);
		});

		it('sends no order at all for an empty list, which is creation order', async () => {
			searchNodes.mockResolvedValue(page());
			await loadSmartCollection(collection(), { limit: 10, sort: [] });
			expect(searchNodes).toHaveBeenCalledWith({
				body: { query: { ...query, sort: [] }, limit: 10, cursor: null }
			});
		});

		it('keeps the saved order when it is not given one', async () => {
			searchNodes.mockResolvedValue(page());
			await loadSmartCollection(collection(), { limit: 10 });
			expect(searchNodes).toHaveBeenCalledWith({ body: { query, limit: 10, cursor: null } });
		});
	});

	describe('narrowed', () => {
		const adhoc: Query = {
			v: 1,
			where: { op: 'and', children: [{ kind: 'type', in: ['wine'] }] },
			sort: []
		};

		it('searches saved AND ad-hoc AND the search text, with the saved sort', async () => {
			searchNodes.mockResolvedValue(page({ total: 3 }));
			const result = await loadSmartCollection(collection(), {
				narrow: { adhoc, basics: { q: 'claret' } },
				limit: 10
			});
			expect(searchNodes).toHaveBeenCalledWith({
				body: {
					query: {
						v: 1,
						where: {
							op: 'and',
							children: [
								{ kind: 'favourite', value: true },
								{ kind: 'type', in: ['wine'] },
								{ kind: 'text', q: 'claret', connections: true }
							]
						},
						sort: [{ by: 'name', dir: 'asc' }]
					},
					limit: 10,
					cursor: null
				}
			});
			expect(result.total).toBe(3);
		});

		it('keeps the collection warnings apart from the search warnings', async () => {
			searchNodes.mockResolvedValue(
				page({ warnings: [{ path: 'where.children[1]', message: 'x' }] })
			);
			const result = await loadSmartCollection(
				collection({ warnings: [{ path: 'where.children[0]', message: 'gone' }] }),
				{ narrow: { adhoc, basics: {} } }
			);
			expect(result.searchWarnings).toEqual([{ path: 'where.children[1]', message: 'x' }]);
			expect(result.warnings).toHaveLength(2);
		});

		it('does not search when the combination is too large', async () => {
			const many = Array.from({ length: 30 }, (_, i) => ({
				kind: 'tag' as const,
				mode: 'any' as const,
				tags: [`t${i}`]
			}));
			const big: Query = { v: 1, where: { op: 'and', children: many }, sort: [] };
			const result = await loadSmartCollection(collection({ definition: big }), {
				narrow: { adhoc: big, basics: {} }
			});
			expect(searchNodes).not.toHaveBeenCalled();
			expect(result).toMatchObject({ items: [], tooLarge: true, total: 0 });
		});

		it('runs the saved search when nothing is narrowed', async () => {
			searchNodes.mockResolvedValue(page());
			await loadSmartCollection(collection(), { narrow: { adhoc: emptyQuery(), basics: {} } });
			expect(searchNodes.mock.calls[0][0].body.query).toEqual(query);
		});
	});

	it('merges server and search warnings without duplicates', async () => {
		searchNodes.mockResolvedValue(
			page({
				warnings: [
					{ path: 'where.children[0]', message: 'gone' },
					{ path: 'sort[0]', message: 'no sort' }
				]
			})
		);
		const result = await loadSmartCollection(
			collection({ warnings: [{ path: 'where.children[0]', message: 'gone' }] }),
			{}
		);
		expect(result.warnings).toEqual([
			{ path: 'where.children[0]', message: 'gone' },
			{ path: 'sort[0]', message: 'no sort' }
		]);
	});

	it('passes the capped total through', async () => {
		searchNodes.mockResolvedValue(page({ total: 1000, total_capped: true }));
		const result = await loadSmartCollection(collection(), {});
		expect(result.total).toBe(1000);
		expect(result.totalCapped).toBe(true);
	});

	it('returns a null query and does not search for a definition it cannot read', async () => {
		const result = await loadSmartCollection(
			collection({ definition: { v: 9 }, warnings: [{ path: 'where', message: 'm' }] }),
			{}
		);
		expect(searchNodes).not.toHaveBeenCalled();
		expect(result).toEqual({
			query: null,
			items: [],
			total: 0,
			totalCapped: false,
			nextCursor: null,
			warnings: [{ path: 'where', message: 'm' }],
			searchWarnings: [],
			tooLarge: false
		});
	});

	it('lets a search failure reject as a SearchError', async () => {
		searchNodes.mockResolvedValue({ error: { detail: 'x' }, response: { status: 500 } });
		await expect(loadSmartCollection(collection(), {})).rejects.toMatchObject({
			name: 'SearchError'
		});
	});
});

describe('manualCollections', () => {
	it('drops smart collections and keeps the order of the rest', () => {
		const list = [
			collection({ id: 'a', kind: 'manual', definition: null }),
			collection({ id: 'b' }),
			collection({ id: 'c', kind: 'manual', definition: null }),
			collection({ id: 'd', kind: 'connections' })
		];
		expect(manualCollections(list).map((c: { id: string }) => c.id)).toEqual(['a', 'c']);
	});
});

describe('describeCollectionCount', () => {
	it('keeps the manual wording', () => {
		const manual = (n: number) => collection({ kind: 'manual', item_count: n });
		expect(describeCollectionCount(manual(0))).toBe('No items');
		expect(describeCollectionCount(manual(1))).toBe('1 item');
		expect(describeCollectionCount(manual(12))).toBe('12 items');
	});

	it('uses the capped label for a smart collection', () => {
		expect(describeCollectionCount(collection({ item_count: 12 }))).toBe('12 items');
		expect(describeCollectionCount(collection({ item_count: 1 }))).toBe('1 item');
		expect(describeCollectionCount(collection({ item_count: 0 }))).toBe('No items');
		expect(describeCollectionCount(collection({ item_count: 1000, item_count_capped: true }))).toBe(
			'1,000+ items'
		);
	});
});

describe('a collection of connections', () => {
	it('counts connections, with the capped label', () => {
		const stars = (n: number, capped = false) =>
			collection({ kind: 'connections', item_count: n, item_count_capped: capped });
		expect(describeCollectionCount(stars(0))).toBe('0 connections');
		expect(describeCollectionCount(stars(1))).toBe('1 connection');
		expect(describeCollectionCount(stars(12))).toBe('12 connections');
		expect(describeCollectionCount(stars(1000, true))).toBe('1,000+ connections');
		expect(describeCollectionCount(stars(1, true))).toBe('1+ connections');
	});

	it('is read on the Connections page, by id or slug', () => {
		expect(isConnections(collection({ kind: 'connections' }))).toBe(true);
		expect(isConnections(collection({ kind: 'dynamic' }))).toBe(false);
		expect(connectionCollectionAddress({ id: 'abc', slug: 'stars' })).toBe(
			'/library/connections?collection=stars'
		);
		expect(
			connectionCollectionAddress({ id: 'abc', slug: '0b0a4f1e-5f0a-4c34-9d3e-1b4f0a3c2d10' })
		).toBe('/library/connections?collection=abc');
	});
});

describe('describeSaveError', () => {
	it('numbers the condition the server rejected', () => {
		const two: Query = {
			v: 1,
			where: {
				op: 'and',
				children: [
					{ kind: 'favourite', value: true },
					{ kind: 'text', op: 'contains', value: 'x' } as never
				]
			},
			sort: []
		};
		const error = new SmartCollectionError(400, 'Bad value', 'where.children[1]', {
			where: [1]
		});
		expect(describeSaveError(error, two)).toBe('Condition 2: Bad value');
	});

	it('uses the message alone without a path', () => {
		expect(describeSaveError(new SmartCollectionError(409, 'Taken'), query)).toBe('Taken');
	});
});

describe('fetchExactCount', () => {
	beforeEach(() => {
		countCollectionItems.mockReset();
	});

	it('returns the exact count', async () => {
		countCollectionItems.mockResolvedValue({ data: { count: 1284 } });
		expect(await fetchExactCount('c1')).toBe(1284);
		expect(countCollectionItems).toHaveBeenCalledWith({
			path: { collection_id: 'c1' },
			signal: undefined
		});
	});

	it('rejects with a typed error on a failed response', async () => {
		countCollectionItems.mockResolvedValue({ error: {}, response: { status: 500 } });
		const error = await fetchExactCount('c1').catch((e: unknown) => e);
		expect(error).toBeInstanceOf(ExactCountError);
		expect((error as ExactCountError).status).toBe(500);
		expect((error as ExactCountError).message).toBe(EXACT_COUNT_ERROR);
	});

	it('wraps a thrown network failure without a status', async () => {
		countCollectionItems.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')));
		const error = await fetchExactCount('c1').catch((e: unknown) => e);
		expect(error).toBeInstanceOf(ExactCountError);
		expect((error as ExactCountError).status).toBeNull();
	});
});

describe('nothingToAddTo', () => {
	it('says there are none to add to', () => {
		expect(nothingToAddTo(false)).toBe('You have no collections to add to yet.');
	});
	it('says why smart collections are not offered when there are some', () => {
		expect(nothingToAddTo(true)).toBe(
			"You have no collections to add to yet. Smart collections choose their own items, so they aren't listed."
		);
	});
});

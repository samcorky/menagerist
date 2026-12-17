import { beforeEach, describe, expect, it, vi } from 'vitest';

const { listEdges, searchEdges } = vi.hoisted(() => ({
	listEdges: vi.fn(),
	searchEdges: vi.fn()
}));
vi.mock('$lib/api/client', () => ({ listEdges, searchEdges }));

import { generalSubjects } from '$lib/query/builder';
import { loadConnectionsPage } from '$lib/query/connections-page';
import { emptyQuery } from '$lib/query/tree';
import type { Query } from '$lib/query/types';

const respond = (status: number, headers: Record<string, string> = {}) =>
	({ status, headers: new Headers(headers) }) as Response;
const field: Query = {
	v: 1,
	where: {
		op: 'and',
		children: [{ kind: 'field', type: 'met-at', key: 'years', op: '>=', value: 2 }]
	},
	sort: []
};

beforeEach(() => vi.resetAllMocks());

describe('loadConnectionsPage', () => {
	it('reads the plain list when there is no filter or sort', async () => {
		listEdges.mockResolvedValue({
			data: [{ id: 'a' }],
			response: respond(200, { link: '</edges?after=c2>; rel="next"', 'Total-Count': '7' })
		});
		const page = await loadConnectionsPage({
			filter: emptyQuery(),
			basics: { type: 'met-at', q: 'truro' },
			nodeId: 'n1',
			cursor: 'z'
		});
		expect(listEdges).toHaveBeenCalledWith({
			query: { after: 'z', limit: 50, type: 'met-at', node_id: 'n1', q: 'truro' }
		});
		expect(searchEdges).not.toHaveBeenCalled();
		expect(page).toMatchObject({ status: 'ok', edges: [{ id: 'a' }], cursor: 'c2', total: 7 });
	});

	it('folds the search box and type into the filter and searches', async () => {
		searchEdges.mockResolvedValue({
			data: { items: [{ id: 'b' }], total: 1, total_capped: false, next_cursor: 'n', warnings: [] },
			response: respond(200)
		});
		const page = await loadConnectionsPage({
			filter: field,
			basics: { type: 'met-at', q: 'truro' },
			nodeId: 'n1'
		});
		expect(listEdges).not.toHaveBeenCalled();
		const body = searchEdges.mock.calls[0][0].body;
		expect(body).toMatchObject({ limit: 50, cursor: null, node_id: 'n1' });
		expect(body.query.where.children.map((c: { kind: string }) => c.kind)).toEqual([
			'field',
			'type',
			'text'
		]);
		expect(page).toMatchObject({ status: 'ok', edges: [{ id: 'b' }], cursor: 'n', total: 1 });
	});

	it('searches for a sort alone', async () => {
		searchEdges.mockResolvedValue({
			data: { items: [], total: 0, total_capped: false, warnings: [] },
			response: respond(200)
		});
		await loadConnectionsPage({
			filter: { ...emptyQuery(), sort: [{ by: 'created', dir: 'desc' }] },
			basics: { type: null, q: '' }
		});
		expect(searchEdges).toHaveBeenCalledOnce();
	});

	it('reports a refused query with the server words, and a failure', async () => {
		searchEdges.mockResolvedValueOnce({
			error: { detail: 'where.children[0]: Not something a connection has.' },
			response: respond(400)
		});
		expect(
			await loadConnectionsPage({ filter: field, basics: { type: null, q: '' } })
		).toMatchObject({ status: 'rejected' });
		listEdges.mockResolvedValueOnce({ error: {}, response: respond(500) });
		expect(
			await loadConnectionsPage({ filter: emptyQuery(), basics: { type: null, q: '' } })
		).toMatchObject({ status: 'failed' });
	});
});

describe('generalSubjects', () => {
	it('offers an item everything and a connection only its text and type', () => {
		expect(generalSubjects().length).toBeGreaterThan(10);
		expect(generalSubjects('connections').map((s) => [s.value, s.label])).toEqual([
			['type', 'Connection type'],
			['text', 'Text']
		]);
	});
});

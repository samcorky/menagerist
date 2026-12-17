import { listEdges, type EdgeResponse } from '$lib/api/client';
import { networkAwareError } from '$lib/api/errors';
import { nextCursor } from '$lib/paging';
import { combinePrefix, readListCount, usesSearch, type PageBasics } from './items-page';
import { fitsLimits } from './limits';
import { runEdgeSearch, SearchError, type SearchWarning } from './search';
import { combine } from './tree';
import type { Path, Query } from './types';

export const CONNECTIONS_PAGE_SIZE = 50;

export type ConnectionsPage =
	| {
			status: 'ok';
			edges: EdgeResponse[];
			cursor: string | null;
			total: number | null;
			totalCapped: boolean;
			warnings: SearchWarning[];
			prefix: Path;
	  }
	| { status: 'too-many' }
	| { status: 'rejected'; detail: string }
	| { status: 'failed'; title: string; description?: string };

/**
 * Load one page of connections, as `loadItemsPage` does items: with no filter conditions or
 * sort it is the plain list (`GET /edges`); otherwise the page's type and search box are folded
 * into the filter and sent to `POST /edges/search`. Either way the next page is read with the
 * cursor the server gave.
 */
export async function loadConnectionsPage(args: {
	filter: Query;
	basics: PageBasics;
	nodeId?: string | null;
	cursor?: string | null;
	limit?: number;
}): Promise<ConnectionsPage> {
	const limit = args.limit ?? CONNECTIONS_PAGE_SIZE;
	const { type, q } = args.basics;
	if (!usesSearch(args.filter)) {
		const result = await listEdges({
			query: {
				after: args.cursor ?? undefined,
				limit,
				...(type && { type }),
				...(args.nodeId && { node_id: args.nodeId }),
				...(q && { q })
			}
		});
		if (result.error || !result.data) return { status: 'failed', ...networkAwareError(result) };
		const counted = readListCount(result.response?.headers);
		return {
			status: 'ok',
			edges: result.data,
			cursor: nextCursor(result.response?.headers.get('link')),
			total: counted.total,
			totalCapped: counted.capped,
			warnings: [],
			prefix: []
		};
	}
	const query = combine(args.filter, { type, q });
	if (!fitsLimits(query)) return { status: 'too-many' };
	try {
		const page = await runEdgeSearch({
			query,
			limit,
			cursor: args.cursor ?? null,
			nodeId: args.nodeId ?? null
		});
		return {
			status: 'ok',
			edges: page.items,
			cursor: page.nextCursor,
			total: page.total,
			totalCapped: page.totalCapped,
			warnings: page.warnings,
			prefix: combinePrefix(args.filter, args.basics)
		};
	} catch (e) {
		if (e instanceof SearchError && e.detail !== null && (e.status === 400 || e.status === 422))
			return { status: 'rejected', detail: e.detail };
		if (e instanceof SearchError)
			return { status: 'failed', title: e.title, description: e.description };
		return { status: 'failed', title: 'Something went wrong' };
	}
}

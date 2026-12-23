import { listNodes, type CollectionResponse } from '$lib/api/client';
import { nextCursor } from '$lib/paging';
import { loadItemsPage, type PageBasics } from '$lib/query/items-page';
import type { Query } from '$lib/query/types';
import { loadSmartCollection } from '$lib/smart-collections';

// The ids of a whole set of items, read a page at a time, for work that takes a set: a linking
// run over a collection, or over every item of a type.

/** The most items one run takes. */
export const MOST_IN_A_RUN = 1000;
// The most the item list gives at once.
const PAGE = 100;

export interface IdPage {
	ids: string[];
	cursor: string | null;
}

export type ReadIds = (after?: string) => Promise<IdPage>;

export async function gatherIds(read: ReadIds, most = MOST_IN_A_RUN) {
	const found = new Set<string>();
	let after: string | undefined;
	do {
		const page = await read(after);
		for (const id of page.ids) found.add(id);
		after = page.cursor ?? undefined;
	} while (after !== undefined && found.size <= most);
	const ids = [...found];
	return { ids: ids.slice(0, most), more: ids.length > most || after !== undefined };
}

/** Pages of the plain item list, narrowed to a type or a collection. */
export function listedIds(query: { type?: string; collection?: string }): ReadIds {
	return async (after) => {
		const result = await listNodes({ query: { ...query, after, limit: PAGE } });
		if (result.error || !result.data) throw new Error('The items could not be read.');
		return {
			ids: result.data.map((item) => item.id),
			cursor: nextCursor(result.response?.headers.get('link'))
		};
	};
}

/** Pages of what a smart collection finds. */
export function smartIds(collection: Pick<CollectionResponse, 'definition' | 'warnings'>): ReadIds {
	return async (after) => {
		const page = await loadSmartCollection(collection, { cursor: after ?? null, limit: PAGE });
		return { ids: page.items.map((item) => item.id), cursor: page.nextCursor };
	};
}

/** Pages of what the item list shows for a filter and its type and search box. */
export function filteredIds(filter: Query, basics: PageBasics): ReadIds {
	return async (after) => {
		const page = await loadItemsPage({ filter, basics, cursor: after ?? null, limit: PAGE });
		if (page.status !== 'ok') throw new Error('The items could not be read.');
		return { ids: page.items.map((item) => item.id), cursor: page.cursor };
	};
}

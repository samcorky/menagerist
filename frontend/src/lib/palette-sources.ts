import {
	listNodeTypes,
	searchEverything as searchApi,
	type NodeTypeResponse,
	type SearchHitResponse,
	type SearchKind
} from '$lib/api/client';
import {
	GROUP_CAPS,
	type PaletteGroup,
	type PaletteLayout,
	type PalettePage,
	matchPages
} from '$lib/palette-search';
import { normaliseQuery } from '$lib/search-palette';

export type GroupKey = PaletteGroup;
// The pages and the actions are matched in the browser, so they are never waited for.
export type AsyncGroupKey = Exclude<GroupKey, 'pages' | 'actions'>;
export type GroupState<T> = { status: 'ok'; rows: T[] } | { status: 'error' };
/** One row of any searched group, as the server ranked it. */
export type Hit = SearchHitResponse;
export type Results = Record<AsyncGroupKey, GroupState<Hit>> & { pages: PalettePage[] };

/** Where the person is, which decides which collection the server favours and how many rows each group gets. */
export type SearchScope = { layout: PaletteLayout };

export const DEFAULT_SCOPE: SearchScope = {
	layout: { order: [], collection: null, caps: { ...GROUP_CAPS } }
};

// The kind the server reports for each group it answers.
const KIND_GROUP: Record<SearchKind, AsyncGroupKey> = {
	item: 'items',
	collection: 'collections',
	view: 'views',
	item_type: 'itemTypes',
	saved_field: 'savedFields',
	example_pack: 'packs',
	user: 'users',
	preference: 'preferences',
	setting: 'settings',
	scheduled_task: 'tasks'
};
const SERVER_GROUPS = Object.values(KIND_GROUP);
const MAX_LIMIT = 50;

const ITEM_TYPE_PAGE = 100;
export const ITEM_TYPE_CAP = 1000;

let typesPromise: Promise<NodeTypeResponse[]> | null = null;
let typesLoaded: NodeTypeResponse[] | null = null;

/** Clears the cached item type list (tests). */
export function resetItemTypeCache(): void {
	typesPromise = null;
	typesLoaded = null;
}

/** The item types already loaded this session, or null before the first load finishes. */
export function cachedItemTypes(): NodeTypeResponse[] | null {
	return typesLoaded;
}

/** Pages through every item type by cursor, stopping at a short page or {@link ITEM_TYPE_CAP}. */
async function fetchItemTypes(): Promise<NodeTypeResponse[]> {
	const all: NodeTypeResponse[] = [];
	let after: string | undefined;
	while (all.length < ITEM_TYPE_CAP) {
		const limit = Math.min(ITEM_TYPE_PAGE, ITEM_TYPE_CAP - all.length);
		const result = await listNodeTypes({ query: after ? { limit, after } : { limit } });
		if (result.error || !result.data) throw new Error('item types unavailable');
		all.push(...result.data);
		if (result.data.length < limit) break;
		after = result.data[result.data.length - 1].id;
	}
	return all;
}

// Loaded once (also used for item row labels); a failed load is dropped so the next search retries.
export function loadItemTypes(): Promise<NodeTypeResponse[]> {
	if (!typesPromise) {
		const attempt = fetchItemTypes();
		typesPromise = attempt;
		void attempt.then(
			(types) => {
				if (typesPromise === attempt) typesLoaded = types;
			},
			() => {
				if (typesPromise === attempt) typesPromise = null;
			}
		);
	}
	return typesPromise;
}

/**
 * Fetches the list again and makes it the cached one. The cached list never learns of a type made
 * elsewhere (another page, an example pack, another device), so whatever shows a choice of types
 * calls this when it opens. A failed refresh leaves the list already held in place.
 */
export function refreshItemTypes(): Promise<NodeTypeResponse[]> {
	const previous = typesPromise;
	const attempt = fetchItemTypes();
	typesPromise = attempt;
	void attempt.then(
		(types) => {
			if (typesPromise === attempt) typesLoaded = types;
		},
		() => {
			if (typesPromise === attempt) typesPromise = previous;
		}
	);
	return attempt;
}

const emptyGroups = (): Omit<Results, 'pages'> => ({
	items: { status: 'ok', rows: [] },
	collections: { status: 'ok', rows: [] },
	views: { status: 'ok', rows: [] },
	itemTypes: { status: 'ok', rows: [] },
	savedFields: { status: 'ok', rows: [] },
	packs: { status: 'ok', rows: [] },
	users: { status: 'ok', rows: [] },
	preferences: { status: 'ok', rows: [] },
	settings: { status: 'ok', rows: [] },
	tasks: { status: 'ok', rows: [] },
	collectionItems: { status: 'ok', rows: [] }
});

/** Search everything and report each group as it settles. */
export async function searchEverything(
	query: string,
	onUpdate: (partial: Partial<Results>) => void,
	isCurrent: () => boolean,
	only?: AsyncGroupKey[],
	scope: SearchScope = DEFAULT_SCOPE
): Promise<void> {
	const q = normaliseQuery(query);
	const emit = (partial: Partial<Results>) => {
		if (isCurrent()) onUpdate(partial);
	};

	if (!q) {
		emit({ ...emptyGroups(), pages: [] });
		return;
	}

	if (!only) emit({ pages: matchPages(q) });
	const wanted = (key: AsyncGroupKey) => !only || only.includes(key);
	const { caps, collection } = scope.layout;

	// One request answers every kind the server knows; a retry asks again for the same.
	// The collection in view rides along, so its items come back marked and ranked first.
	const server = async (): Promise<void> => {
		const groups = SERVER_GROUPS.filter(
			(key) => wanted(key) || (key === 'items' && wanted('collectionItems'))
		);
		if (groups.length === 0) return;
		const room = caps.items + (collection ? caps.collectionItems : 0);
		const limit = Math.min(
			MAX_LIMIT,
			Math.max(...groups.map((key) => (key === 'items' ? room : caps[key])))
		);
		const failed = (keys: AsyncGroupKey[]) =>
			emit(Object.fromEntries(keys.map((key) => [key, { status: 'error' }])));
		try {
			const result = await searchApi({
				query: collection ? { q, limit, collection } : { q, limit }
			});
			if (result.error || !result.data) return failed(groups);
			const down = new Set(result.data.failed.map((kind) => KIND_GROUP[kind]));
			const partial: Partial<Results> = {};
			for (const key of groups) {
				const all = result.data.results.filter((hit) => KIND_GROUP[hit.kind] === key);
				if (key === 'items') {
					const mine = all.filter((hit) => hit.in_collection);
					const others = all.filter((hit) => !hit.in_collection);
					partial.items = down.has(key)
						? { status: 'error' }
						: { status: 'ok', rows: others.slice(0, caps.items) };
					partial.collectionItems = down.has(key)
						? { status: 'error' }
						: { status: 'ok', rows: mine.slice(0, caps.collectionItems) };
				} else {
					partial[key as 'collections'] = down.has(key)
						? { status: 'error' }
						: { status: 'ok', rows: all.slice(0, caps[key]) };
				}
			}
			emit(partial);
		} catch {
			failed(groups);
		}
	};

	await server();
}

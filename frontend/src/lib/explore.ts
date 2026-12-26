import type { NodeTypeResponse } from '$lib/api/client';
import type { ConnectionLookups } from '$lib/query/connection-lookups.svelte';
import type { Catalogue } from '$lib/query/fields';
import { FILTER_PARAM, withFilter } from '$lib/query/items-page';
import type { Condition, Query } from '$lib/query/types';
import type { typeNames } from '$lib/type-names';

/** What a view of Explore is to show, from the search, item type and filters above it. */
export interface ExploreShown {
	query: Query;
	type: string | null;
	/** Whether anything narrows it at all. */
	narrowed: boolean;
	catalogue: Catalogue;
	types: NodeTypeResponse[];
	names: ReturnType<typeof typeNames>;
	connections: ConnectionLookups;
	/** Change parameters in the address; an empty value takes one out. */
	setParams: (values: Record<string, string>, replace?: boolean) => void;
}

/** The parameters every view shares, which go along to another one. */
export function sharedParams(params: URLSearchParams): string {
	const kept = new URLSearchParams();
	for (const name of ['q', 'type', FILTER_PARAM]) {
		const value = params.get(name);
		if (value) kept.set(name, value);
	}
	return kept.toString();
}

/** The address of a view of Explore that shows one collection, whichever kind it is. */
export function onlyCollection(id: string): string {
	const inIt: Condition = { kind: 'collection', mode: 'any', in: [id] };
	return withFilter(new URLSearchParams(), {
		v: 1,
		where: { op: 'and', children: [inIt] },
		sort: []
	}).toString();
}

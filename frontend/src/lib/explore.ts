import type { NodeTypeResponse, ViewResponse } from '$lib/api/client';
import type { Display } from '$lib/connections-map/display';
import type { ConnectionLookups } from '$lib/query/connection-lookups.svelte';
import type { Catalogue } from '$lib/query/fields';
import { FILTER_PARAM } from '$lib/query/items-page';
import type { Query } from '$lib/query/types';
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
	/** What the page is asked to show: the address, or what was saved for a view still as it was. */
	params: URLSearchParams;
	/** Change parameters in the address; an empty value takes one out. */
	setParams: (values: Record<string, string>, replace?: boolean) => void;
	/** The saved view this is, if it is one. */
	saved: ViewResponse | undefined;
	/** How the connections map is drawn. */
	display: Display;
	setDisplay: (display: Display) => void;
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

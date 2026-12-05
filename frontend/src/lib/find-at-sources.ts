import type { ItemSourceResponse, LookupGroupResponse } from '$lib/api/client';
import { canCombine, linkedTo } from '$lib/item-sources';

// Finding a newly created item at its sources (#1149).

type Group<R> = Pick<LookupGroupResponse, 'provider' | 'failure'> & { records: R[] };

/** The record each source without a link is known to hold, going by the item's other links. */
export function sameRecords<R>(
	groups: readonly Group<R>[],
	sources: readonly ItemSourceResponse[]
): Record<string, R> {
	return Object.fromEntries(
		groups
			.filter(
				(group) =>
					!group.failure &&
					group.records.length === 1 &&
					sources.some((source) => source.provider === group.provider && !linkedTo(source))
			)
			.map((group) => [group.provider, group.records[0]])
	);
}

/** What filling in would open: nothing, the one linked source's review, or all side by side. */
export function reviewFor(
	sources: ItemSourceResponse[]
): { source: ItemSourceResponse } | 'combined' | null {
	if (canCombine(sources)) return 'combined';
	const source = sources.find(linkedTo);
	return source ? { source } : null;
}

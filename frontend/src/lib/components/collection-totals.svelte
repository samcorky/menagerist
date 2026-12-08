<script lang="ts">
	import { updateCollection, type CollectionResponse } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import TotalsStrip from '$lib/components/totals-strip.svelte';
	import type { PreferenceOutcome } from '$lib/preferences.svelte';
	import type { Catalogue } from '$lib/query/fields';
	import { collectionTotalsQuery, type Total } from '$lib/totals';

	let {
		collection,
		catalogue,
		typeSlugs,
		label,
		onchange
	}: {
		collection: CollectionResponse;
		catalogue: Catalogue;
		/** The slugs of the item types on the collection, from the type counts. */
		typeSlugs: readonly string[];
		/** The name of the strip's region, where a page shows more than one. */
		label?: string;
		/** The collection as saved after the totals changed. */
		onchange: (collection: CollectionResponse) => void;
	} = $props();

	/** The totals are kept on the collection: `summary`, or `reset_summary` for automatic. */
	async function save(next: Total[] | null): Promise<PreferenceOutcome> {
		const result = await updateCollection({
			path: { collection_id: collection.id },
			body: next === null ? { reset_summary: true } : { summary: next }
		});
		if (result.error || !result.data) {
			if (result.response?.status === 412) {
				return {
					ok: false,
					message: 'This collection was changed elsewhere. Reload it and try again.'
				};
			}
			const { title } = networkAwareError(result);
			return { ok: false, message: title ?? "Couldn't change the totals" };
		}
		onchange(result.data);
		return { ok: true };
	}
</script>

<TotalsStrip
	query={collectionTotalsQuery(collection.id)}
	chosen={(collection.summary ?? null) as Total[] | null}
	{catalogue}
	{typeSlugs}
	{label}
	quietAdd
	itemCount={collection.item_count}
	refreshKey="{collection.id}|{collection.updated_at}"
	onsave={save}
/>

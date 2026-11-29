<script lang="ts">
	import { countNodeTypes, type CollectionResponse } from '$lib/api/client';
	import CollectionTotals from '$lib/components/collection-totals.svelte';
	import type { Catalogue } from '$lib/query/fields';

	let {
		collection,
		catalogue,
		onchange
	}: {
		collection: CollectionResponse;
		catalogue: Catalogue;
		/** The collection as saved after its totals changed. */
		onchange: (collection: CollectionResponse) => void;
	} = $props();

	// The automatic totals depend on the item types in this collection, so count them here.
	// A failed count leaves the strip with only the totals that need no type.
	let typeSlugs = $state<string[]>([]);
	let seq = 0;

	$effect(() => {
		// Read again when the collection's items or its saved totals change.
		void collection.updated_at;
		void collection.item_count;
		const mine = ++seq;
		void countNodeTypes({ query: { collection: collection.id } }).then((result) => {
			if (mine !== seq || !result.data) return;
			typeSlugs = result.data.flatMap((t) => (t.type === null ? [] : [t.type]));
		});
	});
</script>

<CollectionTotals
	{collection}
	{catalogue}
	{typeSlugs}
	label="Totals for {collection.name}"
	{onchange}
/>

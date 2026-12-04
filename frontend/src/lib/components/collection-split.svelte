<script lang="ts">
	import { resolve } from '$app/paths';
	import { inCollectionQuery, itemsHref, notInCollectionQuery } from '$lib/dashboard';
	import type { CollectionSplit } from '$lib/dashboard-sources';
	import { formatCount, formatTotal } from '$lib/query/items-page';

	let { split, class: className = '' }: { split: CollectionSplit; class?: string } = $props();

	const link =
		'underline-offset-2 hover:text-foreground hover:underline focus-visible:text-foreground';
</script>

<!-- Each item counts once, however many collections it is in. -->
<p class={['text-sm text-muted-foreground', className]} data-testid="collection-split">
	<a href={resolve(itemsHref(inCollectionQuery()) as '/items')} class={link}>
		{formatTotal(split.inCollections.total, split.inCollections.capped)} in collections
	</a>
	<span aria-hidden="true">·</span>
	<a href={resolve(itemsHref(notInCollectionQuery()) as '/items')} class={link}>
		{formatCount(split.inNone.total, split.inNone.capped)} in none
	</a>
</p>

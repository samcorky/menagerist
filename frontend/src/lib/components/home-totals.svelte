<script lang="ts">
	import TotalsStrip from '$lib/components/totals-strip.svelte';
	import { homeTotalsChosen, homeTotalsQuery, saveHomeTotals } from '$lib/home-totals';
	import type { Catalogue } from '$lib/query/fields';

	let {
		catalogue,
		typeSlugs,
		itemCount
	}: {
		catalogue: Catalogue;
		/** The slugs of the item types that have items, from the type counts. */
		typeSlugs: readonly string[];
		itemCount: number;
	} = $props();
</script>

<TotalsStrip
	title="Totals"
	query={homeTotalsQuery()}
	chosen={homeTotalsChosen()}
	{catalogue}
	{typeSlugs}
	{itemCount}
	refreshKey="home"
	onsave={saveHomeTotals}
/>

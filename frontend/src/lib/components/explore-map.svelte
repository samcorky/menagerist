<script lang="ts">
	import type { ViewResponse } from '$lib/api/client';
	import ExploreView from '$lib/components/explore-view.svelte';
	import ItemsMap, { forgetWhere, whereLeft } from '$lib/field-types/location/ItemsMap.svelte';
	import { positionOf } from '$lib/saved-views';

	// Explore's map, or one saved from it.
	let { saved, onrenamed }: { saved?: ViewResponse; onrenamed?: (view: ViewResponse) => void } =
		$props();

	const memory = $derived(saved ? `view:${saved.id}` : 'explore');
</script>

<!-- The map keeps the location field it shows in the address, and only one type has it. -->
<ExploreView
	kind="map"
	{saved}
	{onrenamed}
	forgetWithType={() => ['field']}
	position={() => whereLeft(memory)}
	onreset={() => forgetWhere(memory)}
>
	{#snippet children(shown)}
		<ItemsMap
			query={shown.query}
			type={shown.type}
			catalogue={shown.catalogue}
			typeName={shown.names.short}
			narrowed={shown.narrowed}
			{memory}
			start={shown.saved ? positionOf(shown.saved.setup) : null}
			field={{
				value: shown.params.get('field'),
				choose: (value) => shown.setParams({ field: value })
			}}
			class="h-[calc(100dvh-22rem)] min-h-80 sm:h-[calc(100dvh-18rem)]"
		/>
	{/snippet}
</ExploreView>

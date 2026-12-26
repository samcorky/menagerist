<script lang="ts">
	import ExploreView from '$lib/components/explore-view.svelte';
	import ItemsMap from '$lib/field-types/location/ItemsMap.svelte';
</script>

<!-- The map keeps the location field it shows in the address, and only one type has it. -->
<ExploreView title="Map" path="/explore/map" forgetWithType={['field']}>
	{#snippet children(shown)}
		<ItemsMap
			query={shown.query}
			type={shown.type}
			catalogue={shown.catalogue}
			typeName={shown.names.short}
			narrowed={shown.narrowed}
			memory="explore"
			class="h-[calc(100dvh-22rem)] min-h-80 sm:h-[calc(100dvh-18rem)]"
		/>
	{/snippet}
</ExploreView>

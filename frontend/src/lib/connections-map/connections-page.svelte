<script lang="ts">
	import type { ViewResponse } from '$lib/api/client';
	import ExploreView from '$lib/components/explore-view.svelte';
	import ConnectionsControls from './connections-controls.svelte';
	import ConnectionsView from './connections-view.svelte';

	// Explore's connections map, or one saved from it.
	let { saved }: { saved?: ViewResponse } = $props();
</script>

<ExploreView kind="connections" {saved}>
	{#snippet controls(shown)}
		<ConnectionsControls {shown} />
	{/snippet}
	{#snippet children(shown)}
		<ConnectionsView {shown} />
	{/snippet}
</ExploreView>

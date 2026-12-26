<script lang="ts">
	import ExploreView from '$lib/components/explore-view.svelte';
	import ConnectionsControls from '$lib/connections-map/connections-controls.svelte';
	import ConnectionsView from '$lib/connections-map/connections-view.svelte';
</script>

<ExploreView title="Connections map" path="/explore/connections">
	{#snippet controls(shown)}
		<ConnectionsControls {shown} />
	{/snippet}
	{#snippet children(shown)}
		<ConnectionsView {shown} />
	{/snippet}
</ExploreView>

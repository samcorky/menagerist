<script lang="ts">
	import type { ViewResponse } from '$lib/api/client';
	import ExploreView from '$lib/components/explore-view.svelte';
	import Timeline from './timeline.svelte';
	import { choiceParams, timelineChoices } from './words';

	// Explore's timeline, or one saved from it.
	let { saved, onrenamed }: { saved?: ViewResponse; onrenamed?: (view: ViewResponse) => void } =
		$props();
</script>

<!-- Another item type may not have the date chosen; a connection's is there whatever the type. -->
<ExploreView
	kind="timeline"
	{saved}
	{onrenamed}
	forgetWithType={(params) => (params.get('date')?.startsWith('item/') ? ['date'] : [])}
>
	{#snippet children(shown)}
		{const choices = $derived(timelineChoices(shown.params))}
		<Timeline
			query={shown.query}
			itemTypes={shown.types}
			narrowed={shown.narrowed}
			{choices}
			onchoose={(next) =>
				// Going to a period is a step to go back from.
				shown.setParams(choiceParams(next), next.within === choices.within)}
		/>
	{/snippet}
</ExploreView>

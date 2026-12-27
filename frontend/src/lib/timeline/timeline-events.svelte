<script lang="ts">
	import type { EdgeTypeResponse, NodeTypeResponse, TimelineEventResponse } from '$lib/api/client';
	import TimelineEvent from './timeline-event.svelte';
	import { eventKey, periodName, underHeadings } from './words';

	// Dated events in the order given, each under the year or month it is in.
	let {
		events,
		relationships,
		itemTypes,
		about = null,
		within = null,
		headingLevel = 3,
		also = () => null
	}: {
		events: readonly TimelineEventResponse[];
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
		/** The one item it is all about, which then goes without saying. */
		about?: string | null;
		/** The period in view: inside a year, events are listed by month. */
		within?: string | null;
		headingLevel?: 3 | 4;
		/** What to say of the lanes an event is in, if anything. */
		also?: (event: TimelineEventResponse) => string | null;
	} = $props();

	const groups = $derived(underHeadings(events, within));
</script>

<div class="space-y-5">
	{#each groups as group (group.period)}
		<section class="space-y-2">
			<svelte:element this={`h${headingLevel}`} class="font-heading text-lg font-semibold">
				{periodName(group.period)}
			</svelte:element>
			<!-- The line the events are on, with a dot for each. -->
			<ol class="ml-1.5 space-y-3 border-l pl-5">
				{#each group.events as event (eventKey(event))}
					<li
						class="relative flex items-start gap-3 before:absolute before:top-3.5 before:-left-[1.6rem] before:size-2.5 before:rounded-full before:border-2 before:border-background before:bg-foreground"
					>
						<TimelineEvent
							{event}
							{relationships}
							{itemTypes}
							{about}
							period={group.period}
							also={also(event)}
						/>
					</li>
				{/each}
			</ol>
		</section>
	{/each}
</div>

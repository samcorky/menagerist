<script lang="ts">
	import { resolve } from '$app/paths';
	import type { MapItemResponse, NodeTypeResponse, TimelineEventResponse } from '$lib/api/client';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import type { EdgeTypeResponse } from '$lib/api/client';
	import { formatPartialDate } from '$lib/format-date';
	import { appearanceOf } from '$lib/type-inheritance';
	import { eventKey, eventWords, periodName, underHeadings, type JoiningConnection } from './words';

	// Dated events in the order given, each under the year or month it is in.
	let {
		events,
		relationships,
		itemTypes,
		about = null,
		connections = [],
		within = null,
		headingLevel = 3
	}: {
		events: readonly TimelineEventResponse[];
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
		/** The one item it is all about, which then goes without saying. */
		about?: string | null;
		/** That item's connections, to say how it is joined to an item whose own date is shown. */
		connections?: readonly JoiningConnection[];
		/** The period in view: inside a year, events are listed by month. */
		within?: string | null;
		headingLevel?: 3 | 4;
	} = $props();

	const groups = $derived(underHeadings(events, within));
</script>

{#snippet link(item: MapItemResponse)}
	<a
		href={resolve('/items/[id]', { id: item.id })}
		class="font-medium [overflow-wrap:anywhere] underline-offset-4 hover:underline"
	>
		{item.name}
	</a>
{/snippet}

<div class="space-y-5">
	{#each groups as group (group.period)}
		<section class="space-y-2">
			<svelte:element this={`h${headingLevel}`} class="font-heading text-lg font-semibold">
				{periodName(group.period)}
			</svelte:element>
			<!-- The line the events are on, with a dot for each. -->
			<ol class="ml-1.5 space-y-3 border-l pl-5">
				{#each group.events as event (eventKey(event))}
					{@const words = eventWords(event, relationships, about, connections)}
					{@const pictured = words.object ?? words.subject ?? event.item}
					{@const look = appearanceOf(pictured.type, itemTypes)}
					<li
						class="relative flex items-start gap-3 before:absolute before:top-3.5 before:-left-[1.6rem] before:size-2.5 before:rounded-full before:border-2 before:border-background before:bg-foreground"
					>
						{#if pictured.cover_thumbnail_url}
							<img
								src={pictured.cover_thumbnail_url}
								alt=""
								loading="lazy"
								class="size-9 shrink-0 rounded-md object-cover"
							/>
						{:else}
							<TypeIcon
								icon={look.icon}
								colour={look.colour}
								boxed
								class="size-9 shrink-0 text-base"
							/>
						{/if}
						<div class="min-w-0 flex-1 text-sm">
							<p>
								{#if words.subject}{@render link(words.subject)}{/if}
								<span class={words.subject ? 'text-muted-foreground' : ''}>{words.what}</span>
								{#if words.object}{@render link(words.object)}{/if}
							</p>
							<!-- A date no closer than its heading has been said. -->
							{#if event.date !== group.period || words.detail}
								<p class="text-xs text-muted-foreground">
									{#if event.date !== group.period}
										<time datetime={event.date}>{formatPartialDate(event.date, 'long')}</time>
										{#if words.detail}·{/if}
									{/if}
									{words.detail}
								</p>
							{/if}
						</div>
					</li>
				{/each}
			</ol>
		</section>
	{/each}
</div>

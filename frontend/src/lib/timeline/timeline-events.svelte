<script lang="ts">
	import { resolve } from '$app/paths';
	import type { MapItemResponse, NodeTypeResponse, TimelineEventResponse } from '$lib/api/client';
	import NodeSummary from '$lib/components/node-summary.svelte';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import type { EdgeTypeResponse } from '$lib/api/client';
	import { formatPartialDate } from '$lib/format-date';
	import type { AttributesSchema } from '$lib/schema-types';
	import { appearanceOf } from '$lib/type-inheritance';
	import {
		eventKey,
		eventWords,
		kindKey,
		moreLine,
		periodName,
		readFrom,
		underHeadings
	} from './words';

	// Dated events in the order given, each under the year or month it is in.
	let {
		events,
		relationships,
		itemTypes,
		about = null,
		within = null,
		headingLevel = 3
	}: {
		events: readonly TimelineEventResponse[];
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
		/** The one item it is all about, which then goes without saying. */
		about?: string | null;
		/** The period in view: inside a year, events are listed by month. */
		within?: string | null;
		headingLevel?: 3 | 4;
	} = $props();

	const groups = $derived(underHeadings(events, within));

	/** The fields of what holds the date, to show its values as its cards do. */
	function schemaOf(event: TimelineEventResponse): AttributesSchema | null {
		const { on, type } = event.field;
		const held = (on === 'item' ? itemTypes : relationships).find((t) => t.slug === type);
		return ((held?.effective_schema ?? held?.attributes_schema) as AttributesSchema) ?? null;
	}
</script>

{#snippet link(item: Pick<MapItemResponse, 'id' | 'name'>)}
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
					{const words = $derived(eventWords(event, relationships, about))}
					{const pictured = $derived(words.object ?? words.subject ?? event.item)}
					{const look = $derived(appearanceOf(pictured.type, itemTypes))}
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
							{#if event.connections.length > 0}
								<p class="text-muted-foreground" data-testid="event-connections">
									{#each event.connections as joined, n (kindKey(joined))}
										{const more = $derived(moreLine(joined.items.length, joined.total))}
										{#if n > 0}<span aria-hidden="true" class="mx-1">·</span>{/if}
										<span>
											{`${readFrom(joined.type, joined.outgoing, relationships)} `}
											{#each joined.items as named, m (named.id)}
												{m > 0 ? ', ' : ''}{@render link(named)}
											{/each}
											{more ? ` ${more}` : ''}
										</span>
									{/each}
								</p>
							{/if}
							<NodeSummary
								attributes={event.attributes}
								schema={schemaOf(event)}
								surface={event.field.on === 'item' ? 'list' : 'connection'}
								wrap
							/>
						</div>
					</li>
				{/each}
			</ol>
		</section>
	{/each}
</div>

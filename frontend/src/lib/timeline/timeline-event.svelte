<script lang="ts">
	import { resolve } from '$app/paths';
	import type {
		EdgeTypeResponse,
		MapItemResponse,
		NodeTypeResponse,
		TimelineEventResponse
	} from '$lib/api/client';
	import NodeSummary from '$lib/components/node-summary.svelte';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { formatPartialDate } from '$lib/format-date';
	import type { AttributesSchema } from '$lib/schema-types';
	import { appearanceOf } from '$lib/type-inheritance';
	import { eventWords, kindKey, moreLine, readFrom } from './words';

	// One dated event: its picture, what happened, and what goes under it.
	let {
		event,
		relationships,
		itemTypes,
		about = null,
		period,
		also = null
	}: {
		event: TimelineEventResponse;
		relationships: readonly EdgeTypeResponse[];
		itemTypes: readonly NodeTypeResponse[];
		/** The one item it is all about, which then goes without saying. */
		about?: string | null;
		/** The heading it is under: a date no closer than that is not said again. */
		period: string;
		/** The other lanes it is in, to say. */
		also?: string | null;
	} = $props();

	const words = $derived(eventWords(event, relationships, about));
	const pictured = $derived(words.object ?? words.subject ?? event.item);
	const look = $derived(appearanceOf(pictured.type, itemTypes));

	/** The fields of what holds the date, to show its values as its cards do. */
	const schema = $derived.by(() => {
		const { on, type } = event.field;
		const held = (on === 'item' ? itemTypes : relationships).find((t) => t.slug === type);
		return ((held?.effective_schema ?? held?.attributes_schema) as AttributesSchema) ?? null;
	});
</script>

{#snippet link(item: Pick<MapItemResponse, 'id' | 'name'>)}
	<a
		href={resolve('/items/[id]', { id: item.id })}
		class="font-medium [overflow-wrap:anywhere] underline-offset-4 hover:underline"
	>
		{item.name}
	</a>
{/snippet}

{#if pictured.cover_thumbnail_url}
	<img
		src={pictured.cover_thumbnail_url}
		alt=""
		loading="lazy"
		class="size-9 shrink-0 rounded-md object-cover"
	/>
{:else}
	<TypeIcon icon={look.icon} colour={look.colour} boxed class="size-9 shrink-0 text-base" />
{/if}
<div class="min-w-0 flex-1 text-sm">
	<p>
		{#if words.subject}{@render link(words.subject)}{/if}
		<span class={words.subject ? 'text-muted-foreground' : ''}>{words.what}</span>
		{#if words.object}{@render link(words.object)}{/if}
	</p>
	<!-- A date no closer than its heading has been said. -->
	{#if event.date !== period || words.detail}
		<p class="text-xs text-muted-foreground">
			{#if event.date !== period}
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
					{readFrom(joined.type, joined.outgoing, relationships)}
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
		{schema}
		surface={event.field.on === 'item' ? 'list' : 'connection'}
		wrap
	/>
	{#if also}
		<p class="text-xs text-muted-foreground" data-testid="event-lanes">{also}</p>
	{/if}
</div>

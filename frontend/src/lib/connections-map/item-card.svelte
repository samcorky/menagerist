<script lang="ts">
	import { resolve } from '$app/paths';
	import { Waypoints, X } from '@lucide/svelte';
	import type { ConnectionsMapItemResponse } from '$lib/api/client';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import ItemReadings from './item-readings.svelte';
	import { connectionsLine, type Reading } from './words';

	// The item picked on the connections map: what it is, what it is joined to, and where to go next.
	let {
		item,
		typeName,
		look,
		readings,
		onstart,
		onclose
	}: {
		item: ConnectionsMapItemResponse;
		typeName: string;
		look: { icon: string | null; colour: string | null };
		readings: Reading[];
		/** Start the map from this item; left out for the one it starts from. */
		onstart?: () => void;
		onclose: () => void;
	} = $props();

	const here = $derived(readings.reduce((sum, reading) => sum + reading.items.length, 0));
</script>

<section
	data-item-card
	class="absolute top-2 left-2 z-10 flex max-h-[calc(100%-1rem)] w-72 max-w-[calc(100%-1rem)] flex-col rounded-lg border bg-background shadow-lg @max-[40rem]:top-auto @max-[40rem]:bottom-2 @max-[40rem]:max-h-1/2 @max-[40rem]:w-[calc(100%-5.5rem)]"
	aria-label={`${item.name} on the map`}
>
	<div class="flex items-start gap-3 p-3">
		{#if item.cover_thumbnail_url}
			<img src={item.cover_thumbnail_url} alt="" class="size-12 shrink-0 rounded-md object-cover" />
		{:else}
			<TypeIcon icon={look.icon} colour={look.colour} boxed class="size-12 text-xl" />
		{/if}
		<div class="min-w-0 flex-1">
			<a
				class="line-clamp-2 font-medium break-words underline-offset-4 hover:underline"
				href={resolve('/items/[id]', { id: item.id })}
			>
				{item.name}
			</a>
			<p class="text-xs text-muted-foreground">{typeName}</p>
			<p class="text-xs text-muted-foreground">{connectionsLine(item.connections, here)}</p>
		</div>
		<Button
			variant="ghost"
			size="icon-sm"
			class="-mt-1 -mr-1 pointer-coarse:size-11"
			aria-label="Close"
			onclick={onclose}
		>
			<X aria-hidden="true" />
		</Button>
	</div>
	{#if readings.length > 0}
		<div class="min-h-0 space-y-2 overflow-y-auto px-3 pb-3">
			<ItemReadings {readings} most={5} />
		</div>
	{/if}
	{#if onstart}
		<div class="border-t p-2">
			<Button variant="ghost" size="sm" class="w-full pointer-coarse:h-11" onclick={onstart}>
				<Waypoints aria-hidden="true" />
				Start from here
			</Button>
		</div>
	{/if}
</section>

<script lang="ts">
	import { resolve } from '$app/paths';
	import { tick, untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { ChevronRight } from '@lucide/svelte';
	import type { ConnectionsMapResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import type { ExploreShown } from '$lib/explore';
	import ItemReadings from './item-readings.svelte';
	import { connectionsHere, connectionsLine, readingsOf } from './words';

	// The same items and connections as the map, in words: each item, opening to what it is joined
	// to. For a screen reader, the keyboard, or anyone who would rather read.
	let {
		map,
		shown,
		start,
		onstart
	}: {
		map: ConnectionsMapResponse;
		shown: ExploreShown;
		start: string | null;
		onstart: (id: string) => void;
	} = $props();

	const opened = new SvelteSet<string>();
	// The start is what the person asked about, so it is open to begin with.
	const closed = new SvelteSet<string>();
	const isOpen = (id: string) => (id === start ? !closed.has(id) : opened.has(id));

	function toggle(id: string) {
		const set = id === start ? closed : opened;
		if (set.has(id)) set.delete(id);
		else set.add(id);
	}

	// Starting from an item takes its button away, and moves it to the top once the answer is in:
	// the keyboard stays with it both times.
	let list = $state<HTMLUListElement>();
	let moving: string | null = null;
	const focusOn = (id: string) => list?.querySelector<HTMLElement>(`[data-item="${id}"]`)?.focus();

	async function startAt(id: string) {
		moving = id;
		onstart(id);
		await tick();
		focusOn(id);
	}

	$effect(() => {
		void map;
		untrack(() => {
			if (moving !== null && document.activeElement === document.body) focusOn(moving);
			moving = null;
		});
	});

	const here = $derived(connectionsHere(map.connections));
</script>

<ul bind:this={list} class="divide-y rounded-xl border bg-card" aria-label="Items on the map">
	{#each map.items as item (item.id)}
		<li class="px-3 py-2">
			<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
				<Button
					variant="ghost"
					size="icon-sm"
					class="pointer-coarse:size-11"
					aria-expanded={isOpen(item.id)}
					aria-label={`Connections of ${item.name}`}
					disabled={!here.has(item.id)}
					onclick={() => toggle(item.id)}
				>
					<ChevronRight
						class={[
							'transition-transform motion-reduce:transition-none',
							isOpen(item.id) && 'rotate-90'
						]}
						aria-hidden="true"
					/>
				</Button>
				<div class="min-w-0 flex-1">
					<a
						data-item={item.id}
						class="font-medium break-words underline-offset-4 hover:underline"
						href={resolve('/items/[id]', { id: item.id })}
					>
						{item.name}
					</a>
					<p class="text-xs text-muted-foreground">
						{item.type ? shown.names.short(item.type) : 'No item type'} · {connectionsLine(
							item.connections,
							here.get(item.id) ?? 0
						)}
					</p>
				</div>
				{#if item.id !== start}
					<Button
						variant="ghost"
						size="sm"
						class="pointer-coarse:h-11"
						aria-label={`Start from ${item.name}`}
						onclick={() => startAt(item.id)}
					>
						Start from here
					</Button>
				{/if}
			</div>
			{#if isOpen(item.id) && here.has(item.id)}
				<div class="space-y-2 pt-1 pb-2 pl-10">
					<ItemReadings
						readings={readingsOf(item.id, map, shown.connections.relationships ?? [])}
					/>
				</div>
			{/if}
		</li>
	{/each}
</ul>

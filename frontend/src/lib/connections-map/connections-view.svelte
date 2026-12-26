<script lang="ts">
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { List, Waypoints } from '@lucide/svelte';
	import {
		mapConnections,
		type ConnectionsMapRequest,
		type ConnectionsMapResponse
	} from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Combobox from '$lib/components/ui/combobox/index.js';
	import type { ComboboxItem } from '$lib/components/ui/combobox/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import type { ExploreShown } from '$lib/explore';
	import { appearanceOf } from '$lib/type-inheritance';
	import ConnectionsCanvas from './connections-canvas.svelte';
	import ConnectionsList from './connections-list.svelte';
	import { buildGraph, joinedOnly, type Dot, type Graph, type Line } from './graph';
	import { readDisplay, writeDisplay, type Display } from './display';
	import DisplayPanel from './display-panel.svelte';
	import ItemCard from './item-card.svelte';
	import { leftOutLine, lineName, readingsOf, readSteps, shownLine, typeCounts } from './words';

	// Reads the items and connections the address asks for, and shows them: around one item, or
	// those a filter finds. With neither there is nothing to draw, as a whole library is a tangle.
	let { shown }: { shown: ExploreShown } = $props();

	const params = $derived(page.url.searchParams);
	const start = $derived(params.get('start'));

	// As one string, so the map is read again only when what is asked for changes.
	const asked = $derived.by(() => {
		if (!start && !shown.narrowed) return null;
		const relationship = params.get('connection');
		return JSON.stringify({
			start,
			steps: readSteps(params.get('steps')),
			query: shown.query,
			relationships: relationship ? [relationship] : null
		});
	});

	let display = $state.raw(readDisplay());
	function setDisplay(next: Display) {
		display = next;
		writeDisplay(next);
	}

	// What was found, and what of it is shown.
	let found = $state.raw<ConnectionsMapResponse | null>(null);
	const alone = $derived(display.alone);
	const result = $derived(found && !alone ? joinedOnly(found) : found);
	const hidden = $derived((found?.items.length ?? 0) - (result?.items.length ?? 0));
	let loading = $state(false);
	let problem = $state<string | null>(null);

	$effect(() => {
		const body = asked;
		problem = null;
		if (body === null) {
			found = null;
			loading = false;
			return;
		}
		let stale = false;
		loading = true;
		void read(JSON.parse(body) as ConnectionsMapRequest).then((answer) => {
			if (stale) return;
			loading = false;
			if (typeof answer === 'string') {
				problem = answer;
				found = null;
			} else found = answer;
		});
		return () => {
			stale = true;
		};
	});

	/** The map, or why it could not be read. */
	async function read(body: ConnectionsMapRequest): Promise<ConnectionsMapResponse | string> {
		try {
			const answer = await mapConnections({ body });
			if (answer.data) return answer.data;
			if (answer.response?.status === 404) {
				return 'That item no longer exists. Choose another to start from.';
			}
			return errorMessage(answer.error);
		} catch {
			return "Couldn't read your connections. Check that you are online, then try again.";
		}
	}

	// As a string, so that nothing is drawn again when other lookups arrive.
	const directed = $derived(
		(shown.connections.relationships ?? [])
			.filter((type) => type.directional)
			.map((type) => type.slug)
			.join(' ')
	);
	const directional = $derived.by(() => {
		const slugs = directed.split(' ');
		return (type: string) => slugs.includes(type);
	});
	const colourOf = $derived(
		(dot: Dot) => appearanceOf(dot.item.type, shown.types).colour ?? 'gray'
	);

	const iconOf = $derived((dot: Dot) => appearanceOf(dot.item.type, shown.types).icon ?? '');

	const relationships = $derived(shown.connections.relationships ?? []);
	const nameOf = $derived((line: Line, from: string) => lineName(line, from, relationships));

	// The item picked on the map. It goes when what is shown no longer has it.
	let picked = $state<string | null>(null);
	const pickedItem = $derived(result?.items.find((item) => item.id === picked) ?? null);
	let canvas = $state<ConnectionsCanvas>();
	let finder = $state<HTMLButtonElement | null>(null);

	const asList = $derived(params.get('view') === 'list');
	const findable = $derived<ComboboxItem[]>(
		(result?.items ?? []).map((item) => ({
			value: item.id,
			label: item.type ? `${item.name} (${shown.names.short(item.type)})` : item.name
		}))
	);

	function find(id: string) {
		picked = id;
		canvas?.centreOn(id);
	}

	function startFrom(id: string) {
		const item = result?.items.find((i) => i.id === id);
		if (item) shown.connections.rememberItem({ id, name: item.name, type: item.type });
		picked = null;
		shown.setParams({ start: id }, false);
	}

	/** Close the card from inside it, which would otherwise take the keyboard's place with it. */
	function closeCard() {
		picked = null;
		finder?.focus({ preventScroll: true });
	}

	function startFromCard(id: string) {
		closeCard();
		startFrom(id);
	}

	// Built on the last one, so that dots stay where they are when more is shown.
	let graph = $state.raw<Graph | null>(null);
	$effect(() => {
		const map = result;
		// With everything hidden there is still a map, or its options could not bring it back.
		const any = map !== null && map.items.length + hidden > 0;
		untrack(() => {
			graph = any ? buildGraph(map, graph) : null;
			if (!map?.items.some((item) => item.id === picked)) picked = null;
		});
	});
</script>

<svelte:window
	onkeydown={(event) => {
		if (event.key !== 'Escape' || event.defaultPrevented || picked === null) return;
		if ((event.target as Element).closest?.('[data-item-card]')) closeCard();
		else picked = null;
	}}
/>

{#if problem}
	<Alert.Root variant="destructive">
		<Alert.Title>{problem}</Alert.Title>
	</Alert.Root>
{/if}
{#if shown.connections.relationshipsFailed}
	<Alert.Root>
		<Alert.Title>Couldn't read your connection types</Alert.Title>
		<Alert.Description>
			The map has no arrows, and can't be narrowed to one type, until they are read.
			<Button
				variant="outline"
				size="sm"
				class="mt-2 pointer-coarse:h-11"
				onclick={() => shown.connections.retryRelationships()}
			>
				Try again
			</Button>
		</Alert.Description>
	</Alert.Root>
{/if}
{#if result?.warnings.length}
	<Alert.Root>
		<Alert.Title>Part of this no longer applies</Alert.Title>
		<Alert.Description>{result.warnings.map((w) => w.message).join(' ')}</Alert.Description>
	</Alert.Root>
{/if}

{#if graph && result}
	<div class="flex items-center gap-2">
		<p class="flex items-center gap-2 text-sm text-muted-foreground" role="status">
			{asList && found ? shownLine(found) : shownLine(result, hidden)}
			{#if loading}<Spinner class="size-4" aria-hidden="true" />{/if}
		</p>
		<div class="ml-auto flex shrink-0 gap-1.5" role="group" aria-label="Show as">
			<Button
				variant={asList ? 'ghost' : 'secondary'}
				class="pointer-coarse:h-11"
				aria-pressed={!asList}
				onclick={() => shown.setParams({ view: '' })}
			>
				<Waypoints aria-hidden="true" />
				Picture
			</Button>
			<Button
				variant={asList ? 'secondary' : 'ghost'}
				class="pointer-coarse:h-11"
				aria-pressed={asList}
				onclick={() => shown.setParams({ view: 'list' })}
			>
				<List aria-hidden="true" />
				List
			</Button>
		</div>
	</div>
	<!-- The list has every item: what the picture leaves out is a matter of looks. -->
	{#if asList && found}
		<ConnectionsList map={found} {shown} {start} onstart={startFrom} />
	{/if}
	<!-- Hidden rather than taken away, so that it is where it was left. -->
	<ConnectionsCanvas
		bind:this={canvas}
		{graph}
		{display}
		{colourOf}
		{iconOf}
		{directional}
		{nameOf}
		selected={pickedItem?.id ?? null}
		onselect={(id) => (picked = id)}
		label={`A picture of ${shownLine(result, hidden)}. The list has the same in words.`}
		class={asList ? 'hidden' : 'h-[60dvh] min-h-96 sm:h-[calc(100dvh-19rem)] xl:min-h-112'}
	>
		<!-- Beside the card, or above it where there is no room beside. -->
		<div
			class="absolute top-2 right-2 flex w-80 max-w-[calc(100%-1rem)] items-center justify-end gap-2"
		>
			<Combobox.Root
				class="h-9 min-w-0 flex-1"
				aria-label="Find on the map"
				items={findable}
				bind:ref={finder}
				bind:value={() => '', () => {}}
				placeholder="Find on the map"
				searchPlaceholder="Search what is shown…"
				emptyText="Not on the map"
				onValueChange={find}
			/>
			<DisplayPanel {display} onchange={setDisplay} />
		</div>
		{#if pickedItem}
			<ItemCard
				item={pickedItem}
				typeName={pickedItem.type ? shown.names.short(pickedItem.type) : 'No item type'}
				look={appearanceOf(pickedItem.type, shown.types)}
				readings={readingsOf(pickedItem.id, result, relationships)}
				onstart={pickedItem.id === start ? undefined : () => startFromCard(pickedItem.id)}
				onclose={closeCard}
			/>
		{/if}
	</ConnectionsCanvas>
	<ul class="flex flex-wrap gap-x-4 gap-y-1 text-sm" aria-label="Item types on the map">
		{#each typeCounts(result.items) as { type, count } (type)}
			{@const look = appearanceOf(type, shown.types)}
			<li class="flex items-center gap-1.5">
				<TypeIcon icon={look.icon} colour={display.colour ? look.colour : null} />
				{type ? shown.names.short(type) : 'No item type'}
				<span class="text-muted-foreground">{count.toLocaleString('en-GB')}</span>
			</li>
		{/each}
	</ul>
	{#if result.truncated}
		<p class="text-sm text-muted-foreground">{leftOutLine(start !== null)}</p>
	{/if}
{:else if loading}
	<p class="flex items-center gap-2 text-muted-foreground" role="status">
		<Spinner class="size-4" aria-hidden="true" /> Finding connections…
	</p>
{:else if result}
	<p class="text-muted-foreground" role="status">Nothing matches. Try another filter.</p>
{:else if !problem}
	<p class="text-muted-foreground">
		Choose an item to start from, or search and filter to see how those items connect.
	</p>
{/if}

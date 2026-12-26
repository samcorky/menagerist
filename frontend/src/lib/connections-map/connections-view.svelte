<script lang="ts">
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import {
		mapConnections,
		type ConnectionsMapRequest,
		type ConnectionsMapResponse
	} from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import type { ExploreShown } from '$lib/explore';
	import { appearanceOf } from '$lib/type-inheritance';
	import ConnectionsCanvas from './connections-canvas.svelte';
	import { buildGraph, type Dot, type Graph } from './graph';
	import { leftOutLine, readSteps, shownLine, typeCounts } from './words';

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

	let result = $state.raw<ConnectionsMapResponse | null>(null);
	let loading = $state(false);
	let problem = $state<string | null>(null);

	$effect(() => {
		const body = asked;
		problem = null;
		if (body === null) {
			result = null;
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
				result = null;
			} else result = answer;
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

	// Built on the last one, so that dots stay where they are when more is shown.
	let graph = $state.raw<Graph | null>(null);
	$effect(() => {
		const found = result;
		untrack(() => {
			graph = found?.items.length ? buildGraph(found, graph) : null;
		});
	});
</script>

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
	<ConnectionsCanvas
		{graph}
		{colourOf}
		{directional}
		label={`Connections map. ${shownLine(result)}.`}
		class="h-[calc(100dvh-31rem)] min-h-80 sm:h-[calc(100dvh-20rem)]"
	/>
	<div class="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 text-sm">
		<p class="flex items-center gap-2 text-muted-foreground" role="status">
			{shownLine(result)}
			{#if loading}<Spinner class="size-4" aria-hidden="true" />{/if}
		</p>
		<ul class="flex flex-wrap gap-x-4 gap-y-1" aria-label="Item types on the map">
			{#each typeCounts(result.items) as { type, count } (type)}
				{@const look = appearanceOf(type, shown.types)}
				<li class="flex items-center gap-1.5">
					<TypeIcon icon={look.icon} colour={look.colour} />
					{type ? shown.names.short(type) : 'No item type'}
					<span class="text-muted-foreground">{count.toLocaleString('en-GB')}</span>
				</li>
			{/each}
		</ul>
	</div>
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

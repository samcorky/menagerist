<script module lang="ts">
	type View = { lat: number; lon: number; zoom: number };
	import { SvelteMap } from 'svelte/reactivity';

	// Where each map was left, so that coming back from an item finds it there.
	const left = new SvelteMap<string, View>();
	// The areas each map last moved to.
	const movedTo = new SvelteMap<string, string>();

	/** Where the map remembered as this is, or was left; null while it is where it was put. */
	export const whereLeft = (memory: string): View | null => left.get(memory) ?? null;

	/** Forget it, so that the map starts afresh. */
	export function forgetWhere(memory: string) {
		left.delete(memory);
		movedTo.delete(memory);
	}
</script>

<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { onMount, untrack } from 'svelte';
	import { SvelteURL } from 'svelte/reactivity';
	import { Package, X } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		getNode,
		type AreaDetailResponse,
		type MapAreaSchema,
		type MapGroupResponse,
		type MapItemResponse,
		type MapTilesResponse,
		type NodeMapResponse
	} from '$lib/api/client';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import type { Catalogue } from '$lib/query/fields';
	import type { Query } from '$lib/query/types';
	import ClusterMap from './ClusterMap.svelte';
	import { coarsest, precisionOf } from './format';
	import { around, blurGroups, fetchPlaces, WORLD, type Area, type Field } from './map-places';
	import { readPropMeta } from '$lib/schema-meta';
	import { mapSource } from './map-source';
	import { placesAt, type PlaceOfItem } from './place-fields';
	import { areasIn, outlinesBox } from './map-areas';
	import { savedAreas } from '$lib/saved-areas.svelte';
	import { samePlace } from '$lib/saved-views';

	// The places of the items a search finds, on a map, on whichever page asks for it. Moving the
	// map keeps the search; the field chosen is kept in the page's address.
	let {
		query,
		type,
		catalogue,
		typeName,
		narrowed,
		memory,
		start = null,
		field: chosen,
		revision = 0,
		nothing = 'None of your items has a place yet',
		class: mapClass = ''
	}: {
		/** What the items must match. */
		query: Query;
		/** The item type chosen, whose location fields can be told apart. */
		type: string | null;
		catalogue: Catalogue;
		typeName: (slug: string | null) => string;
		/** Whether the person has narrowed what is shown, for the words when nothing has a place. */
		narrowed: boolean;
		/** Where this map was left is remembered under this. */
		memory: string;
		/** Where to be the first time, in place of showing every place found. */
		start?: View | null;
		/** The location field shown, where the page's own address does not hold it. */
		field?: { value: string | null; choose: (value: string) => void };
		/** Changes when the items may have, to read them again. */
		revision?: number;
		/** Said when nothing at all has a place and nothing narrows the search. */
		nothing?: string;
		class?: string;
	} = $props();

	const SETTLE_MS = 250;

	const fieldParam = $derived(chosen ? chosen.value : page.url.searchParams.get('field'));

	// A type with more than one location field can have just one of them shown.
	const fieldChoices = $derived(
		catalogue.fields
			.filter((f) => f.type === type && f.kind === 'location' && !f.archived)
			.map((f) => ({
				value: `${f.key}/${f.subKey ?? ''}`,
				label: f.label,
				field: { key: f.key, sub_key: f.subKey ?? '' }
			}))
	);
	const field = $derived<Field | null>(
		fieldChoices.find((choice) => choice.value === fieldParam)?.field ?? null
	);

	// What the map may show of a place: the least precise of the fields it could be showing.
	const precision = $derived(
		coarsest(
			catalogue.fields
				.filter(
					(f) =>
						f.kind === 'location' &&
						!f.archived &&
						(type === null || f.type === type) &&
						(!field || (f.key === field.key && (f.subKey ?? '') === field.sub_key))
				)
				.map((f) => precisionOf(readPropMeta(f.prop).precision))
		)
	);

	// What is asked for, as one string so that a re-read happens only when it changes.
	const asked = $derived(JSON.stringify({ query, field, revision }));

	let tiles = $state<MapTilesResponse | null | undefined>(undefined);
	let map = $state<ClusterMap>();
	let view = $state.raw<{ area: Area; columns: number } | null>(null);
	let result = $state.raw<NodeMapResponse | null>(null);
	let problem = $state<string | null>(null);
	// Whether the search has no places anywhere, not just none in view.
	let nowhere = $state(false);
	let picked = $state.raw<{
		items: MapItemResponse[];
		count: number;
		area: MapAreaSchema;
	} | null>(null);
	// What the card says of each item picked, read once the card is open.
	let details = $state.raw<Record<string, { places: PlaceOfItem[]; description: string }>>({});
	// Move to what is found the first time, unless the map was left somewhere.
	const from = untrack(() => left.get(memory) ?? start);
	let wantsFit = from === null;
	let reads = 0;

	// The areas searched inside, as one string so they are re-read only when they change.
	const areaIds = $derived(areasIn(query).sort().join());
	// Where it was saved comes before the area searched.
	untrack(() => {
		if (start && !left.has(memory)) movedTo.set(memory, areaIds);
	});
	let outlines = $state.raw<AreaDetailResponse[]>([]);
	$effect(() => {
		const ids = areaIds;
		outlines = [];
		if (!ids) return;
		void Promise.all(ids.split(',').map((id) => savedAreas.outline(id))).then((found) => {
			// The search may have moved on while they were read.
			if (ids === areaIds) outlines = found.filter((area) => area !== null);
		});
	});

	// Move to an area when it is first searched, even if nothing is inside it.
	$effect(() => {
		const box = outlinesBox(outlines);
		if (!box || !view || movedTo.get(memory) === areaIds) return;
		movedTo.set(memory, areaIds);
		map?.fit(box);
	});

	const shownGroups = $derived(blurGroups(result?.groups ?? [], precision));
	const inView = $derived(result?.groups.reduce((sum, g) => sum + g.count, 0) ?? 0);

	function plural(count: number, one: string, many: string): string {
		return `${count.toLocaleString()} ${count === 1 ? one : many}`;
	}
	const countLine = $derived.by(() => {
		if (!result) return '';
		const names = outlines.map((area) => area.name).join(', ');
		const shown = `${plural(inView, 'place', 'places')} in view${names ? ` · outline of ${names}` : ''}`;
		if (!result.unplaced) return shown;
		const without = plural(result.unplaced, 'item has', 'items have');
		return `${shown} · ${result.unplaced_capped ? 'more than ' : ''}${without} no place`;
	});

	async function read(area: Area, columns: number) {
		const mine = ++reads;
		const { query, field } = JSON.parse(asked) as { query: Query; field: Field | null };
		const answer = await fetchPlaces(query, area, columns, field);
		if (mine !== reads) return;
		if (typeof answer === 'string') {
			problem = answer;
			return;
		}
		let none = false;
		if (answer.groups.length === 0) {
			const everywhere = await fetchPlaces(query, WORLD, 1, field);
			if (mine !== reads) return;
			none = typeof everywhere !== 'string' && everywhere.groups.length === 0;
		}
		problem = null;
		nowhere = none;
		result = answer;
	}

	/** Move the map to hold every place the search finds. */
	async function showAll() {
		const { query, field } = JSON.parse(asked) as { query: Query; field: Field | null };
		const everywhere = await fetchPlaces(query, WORLD, 32, field);
		if (typeof everywhere === 'string') return;
		const box = around(blurGroups(everywhere.groups, precision).map((g) => g.area));
		if (box) map?.fit(box);
	}

	// A card stays open while the map moves, but not once something else is asked for.
	$effect(() => {
		void asked;
		picked = null;
	});

	$effect(() => {
		const card = picked;
		details = {};
		if (!card) return;
		const chosen = untrack(() => field);
		for (const { id } of card.items) {
			void getNode({ path: { node_id: id } }).then(({ data }) => {
				// The card may have closed, or moved on to another spot.
				if (!data || picked !== card) return;
				details = {
					...details,
					[id]: {
						places: placesAt(data, catalogue, card.area, chosen),
						description: data.description?.trim() ?? ''
					}
				};
			});
		}
	});

	// Read again when the map moves or what is asked for changes, once it settles.
	$effect(() => {
		void asked;
		const at = view;
		if (!at) return;
		const timer = setTimeout(() => void read(at.area, at.columns), SETTLE_MS);
		return () => clearTimeout(timer);
	});

	// Where the map settled when asked to be somewhere, which its tiles may not let it be quite. It
	// has not been moved until it is somewhere else.
	let settled: View | null = null;

	function onview(area: Area, columns: number, at: View) {
		if (start && !left.has(memory)) settled ??= at;
		if (!settled || !samePlace(settled, at)) left.set(memory, at);
		view = { area, columns };
		if (wantsFit) {
			wantsFit = false;
			// An area being searched is what to show; it moves there once read.
			if (!areaIds) void showAll();
		}
	}

	async function pick(group: MapGroupResponse) {
		if (group.items.length) {
			picked = { items: group.items, count: group.count, area: group.area };
		} else if (!map?.atClosest()) {
			map?.fit(group.area);
		} else {
			// No closer to zoom: ask again about just this group, which parts it.
			const { query, field } = JSON.parse(asked) as { query: Query; field: Field | null };
			const closer = await fetchPlaces(query, group.area, 32, field);
			if (typeof closer === 'string') return void toast.error(closer);
			const items = new SvelteMap(closer.groups.flatMap((g) => g.items).map((i) => [i.id, i]));
			picked = { items: [...items.values()].slice(0, 10), count: group.count, area: group.area };
		}
	}

	function chooseField(value: string) {
		if (chosen) return chosen.choose(value);
		const url = new SvelteURL(page.url);
		if (value) url.searchParams.set('field', value);
		else url.searchParams.delete('field');
		const search = url.search;
		void goto(resolve(`${page.url.pathname}${search}` as '/'), {
			replaceState: true,
			keepFocus: true,
			noScroll: true
		});
	}

	onMount(() => {
		void mapSource().then((found) => (tiles = found));
	});
</script>

<svelte:window
	onkeydown={(event) => {
		if (event.key === 'Escape') picked = null;
	}}
/>

{#if fieldChoices.length > 1}
	<NativeSelect.Root
		aria-label="Which places"
		class="self-start pointer-coarse:h-11"
		value={field ? fieldParam : ''}
		onchange={(event) => chooseField(event.currentTarget.value)}
	>
		<NativeSelect.Option value="">Every place</NativeSelect.Option>
		{#each fieldChoices as choice (choice.value)}
			<NativeSelect.Option value={choice.value}>{choice.label}</NativeSelect.Option>
		{/each}
	</NativeSelect.Root>
{/if}

{#if problem}
	<Alert.Root variant="destructive">
		<Alert.Title>{problem}</Alert.Title>
	</Alert.Root>
{/if}
{#if result?.warnings.length}
	<Alert.Root>
		<Alert.Title>Part of this filter no longer applies</Alert.Title>
		<Alert.Description>{result.warnings.map((w) => w.message).join(' ')}</Alert.Description>
	</Alert.Root>
{/if}

{#if tiles === null}
	<p class="text-muted-foreground">An administrator has turned maps off.</p>
{:else if tiles}
	<div class="relative">
		<ClusterMap
			bind:this={map}
			{tiles}
			groups={shownGroups}
			{outlines}
			start={from}
			label="Map of your items"
			{onview}
			onpick={(group) => void pick(group)}
			class={mapClass}
		/>
		{#if result && result.groups.length === 0}
			<!-- Clear of the zoom buttons in the top left corner. -->
			<div
				class="absolute top-3 right-3 left-14 z-10 mx-auto flex w-fit items-center gap-3 rounded-md border bg-background px-3 py-2 text-sm shadow-sm"
			>
				{#if !nowhere}
					Nothing in this area
					<Button size="sm" class="pointer-coarse:h-11" onclick={() => void showAll()}>
						Show all
					</Button>
				{:else if narrowed || field}
					Nothing that matches has a place
				{:else}
					{nothing}
				{/if}
			</div>
		{/if}
		{#if picked}
			<div
				class="absolute inset-x-2 bottom-2 z-10 mx-auto max-h-[60%] max-w-md overflow-y-auto rounded-lg border bg-background p-2 shadow-lg"
				role="dialog"
				aria-label="At this place"
			>
				<div class="flex items-center justify-between gap-2 pl-2">
					<span class="text-sm font-medium">
						{picked.count === 1 ? 'Here' : `${picked.count.toLocaleString()} places here`}
					</span>
					<Button
						variant="ghost"
						size="icon-sm"
						class="pointer-coarse:size-11"
						aria-label="Close"
						onclick={() => (picked = null)}
					>
						<X aria-hidden="true" />
					</Button>
				</div>
				<ul>
					{#each picked.items as item (item.id)}
						{const detail = $derived(details[item.id])}
						<li>
							<a
								href={resolve('/items/[id]', { id: item.id })}
								class="flex items-start gap-3 rounded-md p-2 hover:bg-muted"
							>
								{#if item.cover_thumbnail_url}
									<img
										src={item.cover_thumbnail_url}
										alt=""
										class="size-12 shrink-0 rounded-md object-cover"
									/>
								{:else}
									<span
										class="flex size-12 shrink-0 items-center justify-center rounded-md bg-muted"
									>
										<Package class="size-5 text-muted-foreground" aria-hidden="true" />
									</span>
								{/if}
								<span class="min-w-0 flex-1">
									<span class="block truncate font-medium">{item.name}</span>
									<span class="block truncate text-xs text-muted-foreground">
										{typeName(item.type)}
									</span>
									{#each detail?.places ?? [] as at, i (i)}
										<span class="mt-1 block border-l-2 border-primary pl-2">
											<span class="block text-xs font-medium text-muted-foreground">
												{at.field}
											</span>
											<span class="block text-sm break-words">{at.place}</span>
										</span>
									{/each}
									{#if picked.items.length === 1 && detail?.description}
										<span class="mt-1 line-clamp-3 block text-sm text-muted-foreground">
											{detail.description}
										</span>
									{/if}
								</span>
							</a>
						</li>
					{/each}
				</ul>
			</div>
		{/if}
	</div>
	<p class="text-sm text-muted-foreground" role="status">{countLine}</p>
{/if}

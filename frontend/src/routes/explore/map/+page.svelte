<script module lang="ts">
	// Where the map was left, so that coming back from an item finds it there.
	const left: { view: { lat: number; lon: number; zoom: number } | null } = { view: null };
</script>

<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { onMount, untrack } from 'svelte';
	import { SvelteMap, SvelteURLSearchParams } from 'svelte/reactivity';
	import { ChevronLeft, Package, SlidersHorizontal, X } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import type {
		MapGroupResponse,
		MapItemResponse,
		MapTilesResponse,
		NodeMapResponse,
		NodeTypeResponse
	} from '$lib/api/client';
	import Page from '$lib/components/page.svelte';
	import QueryBuilder from '$lib/components/query-builder.svelte';
	import QueryChips from '$lib/components/query-chips.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';
	import ClusterMap from '$lib/field-types/location/ClusterMap.svelte';
	import { mapSource } from '$lib/field-types/location/map-source';
	import {
		around,
		fetchPlaces,
		WORLD,
		type Area,
		type Field
	} from '$lib/field-types/location/map-places';
	import { fetchItemFields, fetchSavedFields, type ItemField } from '$lib/item-fields';
	import { cachedItemTypes, refreshItemTypes } from '$lib/palette-sources';
	import { ConnectionLookups } from '$lib/query/connection-lookups.svelte';
	import { buildCatalogue, summaryLookup, type SavedField } from '$lib/query/fields';
	import {
		createFilterWriter,
		FILTER_PARAM,
		INVALID_LINK_MESSAGE,
		readFilter,
		withFilter
	} from '$lib/query/items-page';
	import { collectionNameLookup, fetchAllCollections } from '$lib/collections';
	import { combine, countConditions, emptyQuery, removeAt } from '$lib/query/tree';
	import type { Path, Query } from '$lib/query/types';
	import { inFamilyOrder, typeNames } from '$lib/type-names';

	const SETTLE_MS = 250;

	// The type, search words, field and filter all live in the address.
	const params = $derived(page.url.searchParams);
	const selectedType = $derived(params.get('type'));
	const q = $derived(params.get('q') ?? '');
	const fieldParam = $derived(params.get('field'));
	const filterState = $derived(readFilter(params.get(FILTER_PARAM)));
	const filter = $derived(filterState.query);

	let searchInput = $state(untrack(() => q));
	let filtersOpen = $state(false);
	let filtersFocus = $state<Path | null>(null);
	let filterAnnouncement = $state('');

	let allTypes = $state<NodeTypeResponse[]>(cachedItemTypes() ?? []);
	let typesLoaded = $state(false);
	let itemFields = $state<ItemField[] | null>(null);
	let savedFields = $state<SavedField[] | null>(null);
	let collections = $state<{ id: string; name: string }[] | null>(null);
	let collectionsFailed = $state(false);
	const catalogue = $derived(buildCatalogue(allTypes, typesLoaded, itemFields, savedFields));
	const connections = new ConnectionLookups();
	const lookup = $derived(
		summaryLookup(catalogue, collectionNameLookup(collections), connections.summary)
	);
	$effect(() => connections.ensureFor(filter));
	const names = $derived(typeNames(allTypes));

	// A type with more than one location field can have just one of them shown.
	const fieldChoices = $derived(
		catalogue.fields
			.filter((f) => f.type === selectedType && f.kind === 'location' && !f.archived)
			.map((f) => ({
				value: `${f.key}/${f.subKey ?? ''}`,
				label: f.label,
				field: { key: f.key, sub_key: f.subKey ?? '' }
			}))
	);
	const field = $derived<Field | null>(
		fieldChoices.find((choice) => choice.value === fieldParam)?.field ?? null
	);

	// What is asked for, as one string so that a re-read happens only when it changes.
	const asked = $derived(
		JSON.stringify({ query: combine(filter, { type: selectedType, q }), field })
	);

	let tiles = $state<MapTilesResponse | null | undefined>(undefined);
	let map = $state<ClusterMap>();
	let view = $state.raw<{ area: Area; columns: number } | null>(null);
	let result = $state.raw<NodeMapResponse | null>(null);
	let problem = $state<string | null>(null);
	// Whether the search has no places anywhere, not just none in view.
	let nowhere = $state(false);
	let picked = $state.raw<{ items: MapItemResponse[]; count: number } | null>(null);
	// Move to what is found the first time, unless the map was left somewhere.
	let wantsFit = left.view === null;
	let reads = 0;

	const inView = $derived(result?.groups.reduce((sum, g) => sum + g.count, 0) ?? 0);

	function plural(count: number, one: string, many: string): string {
		return `${count.toLocaleString()} ${count === 1 ? one : many}`;
	}
	const countLine = $derived.by(() => {
		if (!result) return '';
		const shown = `${plural(inView, 'place', 'places')} in view`;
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
		const box = around(everywhere.groups.map((g) => g.area));
		if (box) map?.fit(box);
	}

	// A card stays open while the map moves, but not once something else is asked for.
	$effect(() => {
		void asked;
		picked = null;
	});

	// Read again when the map moves or what is asked for changes, once it settles.
	$effect(() => {
		void asked;
		const at = view;
		if (!at) return;
		const timer = setTimeout(() => void read(at.area, at.columns), SETTLE_MS);
		return () => clearTimeout(timer);
	});

	function onview(area: Area, columns: number, at: NonNullable<typeof left.view>) {
		left.view = at;
		view = { area, columns };
		if (wantsFit) {
			wantsFit = false;
			void showAll();
		}
	}

	async function pick(group: MapGroupResponse) {
		if (group.items.length) {
			picked = { items: group.items, count: group.count };
		} else if (!map?.atClosest()) {
			map?.fit(group.area);
		} else {
			// No closer to zoom: ask again about just this group, which parts it.
			const { query, field } = JSON.parse(asked) as { query: Query; field: Field | null };
			const closer = await fetchPlaces(query, group.area, 32, field);
			if (typeof closer === 'string') return void toast.error(closer);
			const items = new SvelteMap(closer.groups.flatMap((g) => g.items).map((i) => [i.id, i]));
			picked = { items: [...items.values()].slice(0, 10), count: group.count };
		}
	}

	function go(next: URLSearchParams, replace = true) {
		const search = next.toString();
		void goto(resolve(search ? `/explore/map?${search}` : '/explore/map'), {
			replaceState: replace,
			keepFocus: true,
			noScroll: true
		});
	}

	function setParam(name: string, value: string) {
		const next = new SvelteURLSearchParams(page.url.searchParams);
		if (value) next.set(name, value);
		else next.delete(name);
		if (name === 'type') next.delete('field');
		go(next);
	}

	$effect(() => {
		const words = searchInput.trim();
		if (words === untrack(() => q)) return;
		const timer = setTimeout(() => setParam('q', words), 300);
		return () => clearTimeout(timer);
	});

	const writer = createFilterWriter((next: Query, replace: boolean) =>
		go(withFilter(page.url.searchParams, next), replace)
	);
	$effect(() => () => writer.cancel());
	$effect(() => {
		if (!filtersOpen) writer.flush();
	});

	$effect(() => {
		if (!filterState.invalid) return;
		untrack(() => {
			toast.error(INVALID_LINK_MESSAGE);
			setParam(FILTER_PARAM, '');
		});
	});

	function openFilters(focus: Path | null) {
		filtersFocus = focus;
		writer.startSession();
		filtersOpen = true;
	}

	function removeFilter(path: Path, text: string) {
		writer.startSession();
		writer.write(removeAt(filter, path));
		filterAnnouncement = `Filter removed: ${text}.`;
	}

	function clearFilters() {
		writer.startSession();
		writer.write(emptyQuery());
		filterAnnouncement = 'Filters cleared.';
	}

	async function loadCollections() {
		collectionsFailed = false;
		const all = await fetchAllCollections();
		collections = all;
		collectionsFailed = all === null;
	}

	onMount(() => {
		void mapSource().then((found) => (tiles = found));
		refreshItemTypes().then(
			(types) => {
				allTypes = types;
				typesLoaded = true;
			},
			() => (typesLoaded = true)
		);
		void fetchItemFields().then((fields) => (itemFields = fields));
		void fetchSavedFields().then((fields) => (savedFields = fields));
		void loadCollections();
	});
</script>

<svelte:head>
	<title>Map - Menagerist</title>
</svelte:head>

<svelte:window
	onkeydown={(event) => {
		if (event.key === 'Escape') picked = null;
	}}
/>

<Page width="fluid" class="gap-3">
	<div>
		<a
			href={resolve('/explore')}
			class="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground pointer-coarse:min-h-11"
		>
			<ChevronLeft class="size-4" aria-hidden="true" />
			Explore
		</a>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Map</h1>
	</div>

	<div class="flex flex-wrap items-center gap-2">
		<SearchField
			bind:value={searchInput}
			placeholder="Search your items…"
			aria-label="Search your items"
			maxlength={200}
			class="basis-full sm:max-w-sm sm:flex-1 sm:basis-auto"
		/>
		<NativeSelect.Root
			aria-label="Item type"
			class="pointer-coarse:h-11"
			value={selectedType ?? ''}
			onchange={(event) => setParam('type', event.currentTarget.value)}
		>
			<NativeSelect.Option value="">All types</NativeSelect.Option>
			{#each inFamilyOrder(allTypes) as type (type.slug)}
				<NativeSelect.Option value={type.slug}>{names.path(type.slug)}</NativeSelect.Option>
			{/each}
		</NativeSelect.Root>
		{#if fieldChoices.length > 1}
			<NativeSelect.Root
				aria-label="Which places"
				class="pointer-coarse:h-11"
				value={field ? fieldParam : ''}
				onchange={(event) => setParam('field', event.currentTarget.value)}
			>
				<NativeSelect.Option value="">Every place</NativeSelect.Option>
				{#each fieldChoices as choice (choice.value)}
					<NativeSelect.Option value={choice.value}>{choice.label}</NativeSelect.Option>
				{/each}
			</NativeSelect.Root>
		{/if}
		<Button variant="outline" class="pointer-coarse:h-11" onclick={() => openFilters(null)}>
			<SlidersHorizontal aria-hidden="true" />
			Filters
			{#if countConditions(filter)}
				<Badge variant="secondary">{countConditions(filter)}</Badge>
			{/if}
		</Button>
	</div>

	<QueryChips
		query={filter}
		{lookup}
		{catalogue}
		onopen={(path) => openFilters(path)}
		onremove={removeFilter}
		onclear={clearFilters}
	/>
	<span class="sr-only" role="status">{filterAnnouncement}</span>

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
				groups={result?.groups ?? []}
				start={left.view}
				label="Map of your items"
				{onview}
				onpick={(group) => void pick(group)}
				class="h-[calc(100dvh-22rem)] min-h-80 sm:h-[calc(100dvh-18rem)]"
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
					{:else if q || selectedType || countConditions(filter) || field}
						Nothing that matches has a place
					{:else}
						None of your items has a place yet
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
							<li>
								<a
									href={resolve('/items/[id]', { id: item.id })}
									class="flex items-center gap-3 rounded-md p-2 hover:bg-muted"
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
									<span class="min-w-0">
										<span class="block truncate font-medium">{item.name}</span>
										<span class="block truncate text-xs text-muted-foreground">
											{names.short(item.type)}
										</span>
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
</Page>

<QueryBuilder
	bind:open={filtersOpen}
	query={filter}
	{catalogue}
	{collections}
	{collectionsFailed}
	onretrycollections={() => void loadCollections()}
	{connections}
	focus={filtersFocus}
	sortable={false}
	onchange={(next, { debounce }) => writer.write(next, { debounce })}
/>

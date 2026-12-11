<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { onMount, untrack } from 'svelte';
	import { SvelteURLSearchParams } from 'svelte/reactivity';
	import { ChevronLeft, SlidersHorizontal } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import type { NodeTypeResponse } from '$lib/api/client';
	import Page from '$lib/components/page.svelte';
	import QueryBuilder from '$lib/components/query-builder.svelte';
	import QueryChips from '$lib/components/query-chips.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';
	import ItemsMap from '$lib/field-types/location/ItemsMap.svelte';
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

	// The type, search words and filter live in the address; the map keeps its field there too.
	const params = $derived(page.url.searchParams);
	const selectedType = $derived(params.get('type'));
	const q = $derived(params.get('q') ?? '');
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

	<ItemsMap
		query={combine(filter, { type: selectedType, q })}
		type={selectedType}
		{catalogue}
		typeName={names.short}
		narrowed={q !== '' || selectedType !== null || countConditions(filter) > 0}
		memory="explore"
		class="h-[calc(100dvh-22rem)] min-h-80 sm:h-[calc(100dvh-18rem)]"
	/>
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

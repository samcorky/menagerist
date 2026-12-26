<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { onMount, untrack, type Snippet } from 'svelte';
	import { SvelteURLSearchParams } from 'svelte/reactivity';
	import { ChevronLeft, MapPinned, SlidersHorizontal, Waypoints } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import type { NodeTypeResponse } from '$lib/api/client';
	import Page from '$lib/components/page.svelte';
	import QueryBuilder from '$lib/components/query-builder.svelte';
	import QueryChips from '$lib/components/query-chips.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';
	import { collectionNameLookup, fetchAllCollections } from '$lib/collections';
	import { sharedParams, type ExploreShown } from '$lib/explore';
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
	import { combine, countConditions, emptyQuery, removeAt } from '$lib/query/tree';
	import type { Path, Query } from '$lib/query/types';
	import { inFamilyOrder, typeNames } from '$lib/type-names';

	// The frame every view of Explore has: which view, and what it shows. The search words, item
	// type and filter are in the address and go along when the view is changed.
	let {
		title,
		path,
		forgetWithType = [],
		controls,
		children
	}: {
		title: string;
		path: '/explore/map' | '/explore/connections';
		/** Parameters of this view that mean nothing once another item type is chosen. */
		forgetWithType?: string[];
		/** The view's own controls, before the filters. */
		controls?: Snippet<[ExploreShown]>;
		children: Snippet<[ExploreShown]>;
	} = $props();

	const VIEWS = [
		{ path: '/explore/map', label: 'Map', icon: MapPinned },
		{ path: '/explore/connections', label: 'Connections map', icon: Waypoints }
	] as const;

	const params = $derived(page.url.searchParams);
	const selectedType = $derived(params.get('type'));
	const q = $derived(params.get('q') ?? '');
	const filterState = $derived(readFilter(params.get(FILTER_PARAM)));
	const filter = $derived(filterState.query);
	const shared = $derived(sharedParams(params));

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

	const shown = $derived<ExploreShown>({
		query: combine(filter, { type: selectedType, q }),
		type: selectedType,
		narrowed: q !== '' || selectedType !== null || countConditions(filter) > 0,
		catalogue,
		types: allTypes,
		names,
		connections,
		setParams
	});

	/** The view with what is shared, or the one already open with everything it has. */
	function hrefOf(to: typeof path) {
		const search = to === path ? params.toString() : shared;
		return resolve(search ? `${to}?${search}` : to);
	}

	function go(next: URLSearchParams, replace = true) {
		const search = next.toString();
		void goto(resolve(search ? `${path}?${search}` : path), {
			replaceState: replace,
			keepFocus: true,
			noScroll: true
		});
	}

	function setParams(values: Record<string, string>, replace = true) {
		const next = new SvelteURLSearchParams(page.url.searchParams);
		for (const [name, value] of Object.entries(values)) {
			if (value) next.set(name, value);
			else next.delete(name);
		}
		if ('type' in values) for (const name of forgetWithType) next.delete(name);
		go(next, replace);
	}

	// Going back changes the words in the address, so the box follows; what it wrote itself does not
	// come back to it, or it would take away a letter typed meanwhile.
	let written = untrack(() => q);
	$effect(() => {
		const words = q;
		if (words === written) return;
		written = words;
		searchInput = words;
	});

	$effect(() => {
		const words = searchInput.trim();
		if (words === untrack(() => q)) return;
		const timer = setTimeout(() => {
			written = words;
			setParams({ q: words });
		}, 300);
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
			setParams({ [FILTER_PARAM]: '' });
		});
	});

	function openFilters(focus: Path | null) {
		filtersFocus = focus;
		writer.startSession();
		filtersOpen = true;
	}

	function removeFilter(at: Path, text: string) {
		writer.startSession();
		writer.write(removeAt(filter, at));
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
	<title>{title} - Menagerist</title>
</svelte:head>

<Page width="fluid" class="gap-3">
	<div class="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
		<div>
			<a
				href={resolve('/explore')}
				class="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground pointer-coarse:min-h-11"
			>
				<ChevronLeft class="size-4" aria-hidden="true" />
				Explore
			</a>
			<h1 class="font-heading text-3xl font-semibold tracking-tight">{title}</h1>
		</div>
		<nav aria-label="Views of Explore" class="flex gap-1.5">
			{#each VIEWS as view (view.path)}
				<Button
					variant={view.path === path ? 'secondary' : 'ghost'}
					class="pointer-coarse:h-11"
					href={hrefOf(view.path)}
					aria-current={view.path === path ? 'page' : undefined}
				>
					<view.icon aria-hidden="true" />
					{view.label}
				</Button>
			{/each}
		</nav>
	</div>

	{@render controls?.(shown)}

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
			onchange={(event) => setParams({ type: event.currentTarget.value })}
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
		onopen={(at) => openFilters(at)}
		onremove={removeFilter}
		onclear={clearFilters}
	/>
	<span class="sr-only" role="status">{filterAnnouncement}</span>

	{@render children(shown)}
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

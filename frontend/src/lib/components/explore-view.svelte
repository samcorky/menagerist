<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { onDestroy, onMount, untrack, type Snippet } from 'svelte';
	import { SvelteURLSearchParams } from 'svelte/reactivity';
	import { BookmarkPlus, ChevronLeft, SlidersHorizontal } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import type { NodeTypeResponse, ViewResponse } from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import { staysOnPage } from '$lib/back-layers';
	import Page from '$lib/components/page.svelte';
	import QueryBuilder from '$lib/components/query-builder.svelte';
	import QueryChips from '$lib/components/query-chips.svelte';
	import SaveViewDialog from '$lib/components/save-view-dialog.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import ViewMenu from '$lib/components/view-menu.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';
	import { collectionNameLookup, fetchAllCollections } from '$lib/collections';
	import { readDisplay, writeDisplay, type Display } from '$lib/connections-map/display';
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
	import {
		displayOf,
		EDITED_PARAM,
		EXPLORE_PATHS,
		forgetLook,
		isChanged,
		keepLook,
		keptLook,
		paramsOf,
		positionOf,
		setupOf,
		updatedSetup,
		updateSetup,
		VIEW_KIND_LABELS,
		viewPath,
		type Position,
		type ViewKind
	} from '$lib/saved-views';
	import { VIEW_KIND_ICONS } from '$lib/view-icons';
	import { inFamilyOrder, typeNames } from '$lib/type-names';

	// The frame every view of Explore has: which view, and what it shows. The search words, item
	// type and filter are in the address and go along when the view is changed. A saved view shows
	// what was saved until something is changed, and from then on all of it is in the address too.
	let {
		kind,
		saved: opened,
		onrenamed,
		position = () => null,
		onreset,
		forgetWithType = () => [],
		controls,
		children
	}: {
		kind: ViewKind;
		/** The saved view this is, if it is one. */
		saved?: ViewResponse;
		/** Told before its address changes, as the page at the new one is still this. */
		onrenamed?: (view: ViewResponse) => void;
		/** Where the map is now, for a view that has one. */
		position?: () => Position | null;
		/** Forget where the map was moved to. */
		onreset?: () => void;
		/** Parameters of this view that mean nothing once another item type is chosen. */
		forgetWithType?: (params: URLSearchParams) => string[];
		/** The view's own controls, before the filters. */
		controls?: Snippet<[ExploreShown]>;
		children: Snippet<[ExploreShown]>;
	} = $props();

	const VIEWS = (Object.keys(EXPLORE_PATHS) as ViewKind[]).map((kind) => ({
		kind,
		label: VIEW_KIND_LABELS[kind],
		icon: VIEW_KIND_ICONS[kind]
	}));

	// As it was last saved, which an update changes.
	let saved = $state.raw(untrack(() => opened));
	const title = $derived(saved?.name ?? VIEWS.find((view) => view.kind === kind)!.label);
	const path = $derived(saved ? viewPath(saved.slug) : EXPLORE_PATHS[kind]);

	const params = $derived(
		saved && !page.url.searchParams.has(EDITED_PARAM)
			? paramsOf(saved.setup)
			: page.url.searchParams
	);
	// A saved view is drawn its own way, and changing that leaves the usual way alone.
	let display = $state.raw(
		untrack(() => (opened ? (keptLook(opened.id) ?? displayOf(opened.setup)) : readDisplay()))
	);
	function setDisplay(next: Display) {
		display = next;
		if (saved) keepLook(saved.id, next);
		else writeDisplay(next);
	}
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
		params,
		setParams,
		saved,
		display,
		setDisplay
	});

	const canSave = $derived(auth.can('views:view:write'));
	// Until the map is moved, or where maps are turned off, it is where it was saved.
	const besides = () => ({
		display,
		position: position() ?? (saved ? positionOf(saved.setup) : null)
	});
	const changed = $derived(saved !== undefined && isChanged(saved.setup, params, besides()));
	const unreadable = $derived(saved?.warnings.filter((warning) => warning.path === '') ?? []);
	let saving = $state(false);
	let updating = $state(false);
	let updateError = $state<string | null>(null);
	// Counts up to put the map back where it was saved.
	let resets = $state(0);

	async function update() {
		if (!saved || updating) return;
		updating = true;
		updateError = null;
		const answer = await updateSetup(saved.id, updatedSetup(saved.setup, params, besides()));
		updating = false;
		if (gone) return;
		if (typeof answer === 'string') {
			updateError = answer;
			return;
		}
		saved = answer;
		toast.success('View updated');
		// Unless something else was changed meanwhile, which is still to be saved.
		if (!isChanged(answer.setup, params, besides())) void open(viewPath(answer.slug), true);
	}
	let gone = false;
	onDestroy(() => (gone = true));

	async function backToSaved() {
		if (!saved) return;
		display = displayOf(saved.setup);
		forgetLook(saved.id);
		updateError = null;
		// First what is searched, or the map would go to where the changed search was.
		await open(viewPath(saved.slug), true);
		if (gone) return;
		if (onreset) {
			onreset();
			resets += 1;
		}
	}

	function open(address: string, replace = false) {
		return goto(resolve(address as '/'), {
			replaceState: replace,
			keepFocus: replace,
			noScroll: replace
		});
	}

	/** The view with what is shared, or the one already open with everything it has. */
	function hrefOf(to: ViewKind) {
		const search = to === kind ? page.url.searchParams.toString() : shared;
		const address = to === kind ? path : EXPLORE_PATHS[to];
		return resolve((search ? `${address}?${search}` : address) as '/');
	}

	function go(next: URLSearchParams, replace = true) {
		next.delete(EDITED_PARAM);
		let search = next.toString();
		if (saved) {
			const before = { display: displayOf(saved.setup), position: null };
			// Back to what was saved is its plain address again.
			if (!isChanged(saved.setup, next, before)) search = '';
			else search = `${search}${search ? '&' : ''}${EDITED_PARAM}=1`;
		}
		void goto(resolve((search ? `${path}?${search}` : path) as '/'), {
			replaceState: replace,
			keepFocus: true,
			noScroll: true
		});
	}

	function setParams(values: Record<string, string>, replace = true) {
		const next = new SvelteURLSearchParams(params);
		for (const [name, value] of Object.entries(values)) {
			if (value) next.set(name, value);
			else next.delete(name);
		}
		if ('type' in values) for (const name of forgetWithType(params)) next.delete(name);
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
		go(withFilter(params, next), replace)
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
		const all = await fetchAllCollections({ counts: false });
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
		<div class="flex flex-wrap items-center gap-1.5">
			<!-- On a phone the names need the room. -->
			<nav aria-label="Views of Explore" class="flex gap-1.5 max-sm:gap-0 max-sm:[&_svg]:hidden">
				{#each VIEWS as view (view.kind)}
					<Button
						variant={view.kind === kind ? 'secondary' : 'ghost'}
						class="pointer-coarse:h-11"
						href={hrefOf(view.kind)}
						aria-current={view.kind === kind ? 'page' : undefined}
					>
						<view.icon aria-hidden="true" />
						{view.label}
					</Button>
				{/each}
			</nav>
			{#if canSave && saved}
				<ViewMenu
					view={saved}
					onchanged={(view) => {
						if (gone) return;
						// What was changed here and not yet saved stays in the address.
						const search = page.url.search;
						// Otherwise the dialog it was changed in would close.
						if (view.slug !== saved?.slug) staysOnPage();
						saved = view;
						onrenamed?.(view);
						void open(`${viewPath(view.slug)}${search}`, true);
					}}
					ondeleted={() => {
						if (!gone) void open('/explore');
					}}
					onrestored={(view) => void open(viewPath(view.slug))}
				/>
			{/if}
			{#if canSave && !saved}
				<Button
					variant="outline"
					class="pointer-coarse:h-11"
					aria-haspopup="dialog"
					onclick={() => (saving = true)}
				>
					<BookmarkPlus aria-hidden="true" />
					Save view
				</Button>
			{/if}
		</div>
	</div>

	{#if saved && changed}
		<section
			aria-label="Changed view"
			class="flex flex-wrap items-center gap-2 rounded-xl border bg-muted/40 px-3 py-2"
		>
			<p class="mr-auto text-sm font-medium" role="status">Changed since you saved it</p>
			{#if canSave}
				<Button
					variant="outline"
					size="sm"
					class="pointer-coarse:h-11"
					disabled={updating}
					onclick={() => void update()}
				>
					{updating ? 'Updating…' : 'Update'}
				</Button>
				<Button
					variant="outline"
					size="sm"
					class="pointer-coarse:h-11"
					aria-haspopup="dialog"
					onclick={() => (saving = true)}
				>
					Save as new
				</Button>
			{/if}
			<Button
				variant="ghost"
				size="sm"
				class="pointer-coarse:h-11"
				onclick={() => void backToSaved()}
			>
				Back to saved
			</Button>
			{#if updateError}
				<p role="alert" class="basis-full text-sm text-destructive">{updateError}</p>
			{/if}
		</section>
	{/if}
	<!-- Conditions that no longer apply are said below, for the search as it is now. -->
	{#if saved && unreadable.length}
		<Alert.Root>
			<Alert.Title>Part of this view no longer applies</Alert.Title>
			<Alert.Description>{unreadable.map((w) => w.message).join(' ')}</Alert.Description>
		</Alert.Root>
	{/if}

	<div class="flex flex-wrap items-center gap-2">
		{@render controls?.(shown)}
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

	{#key resets}
		{@render children(shown)}
	{/key}
</Page>

<SaveViewDialog
	bind:open={saving}
	setup={() => setupOf(kind, params, besides())}
	onsaved={(view) => {
		toast.success('View saved');
		void open(viewPath(view.slug));
	}}
/>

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

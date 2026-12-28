<script lang="ts">
	import { leavingPage } from '$lib/leaving-page';
	import { readViewMode, writeViewMode, type ViewMode } from '$lib/view-mode';
	import KeptTimeline from '$lib/timeline/kept-timeline.svelte';
	import ViewToggle from '$lib/components/view-toggle.svelte';
	import ItemsMap from '$lib/field-types/location/ItemsMap.svelte';
	import { mapSource } from '$lib/field-types/location/map-source';
	import IconButton from '$lib/components/icon-button.svelte';
	import Page from '$lib/components/page.svelte';
	import { beforeNavigate, goto } from '$app/navigation';
	import { staysOnPage } from '$lib/back-layers';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import NodeSkeleton from '$lib/components/node-skeleton.svelte';
	import ListFoot from '$lib/components/list-foot.svelte';
	import {
		Download,
		EyeOff,
		HousePlus,
		Library,
		ListChecks,
		Pencil,
		Plus,
		SlidersHorizontal,
		Star,
		TriangleAlert,
		SearchX,
		Trash2,
		X,
		Waypoints
	} from '@lucide/svelte';
	import ShareIcon from '$lib/components/share-icon.svelte';
	import { tick, untrack } from 'svelte';
	import { SvelteURLSearchParams } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import { absoluteUrl, shareLinkWithFeedback } from '$lib/share';
	import {
		type MapTilesResponse,
		addItemsToCollection,
		countNodeTypes,
		deleteCollection,
		getCollection,
		getCollectionExportOptions,
		listNodes,
		removeItemFromCollection,
		removeItemsFromCollection,
		updateCollection,
		type CollectionExportOptionsResponse,
		type CollectionListEntry,
		type CollectionResponse,
		type NodeResponse,
		type NodeTypeCountResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import ExportFlow from '$lib/components/export-flow.svelte';
	import type { ExportRequest } from '$lib/preset-packs';
	import CollectionExportDialog from '$lib/components/collection-export-dialog.svelte';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { fetchItemFields, fetchSavedFields, type ItemField } from '$lib/item-fields';
	import NarrowedBar from '$lib/components/narrowed-bar.svelte';
	import QueryBuilder from '$lib/components/query-builder.svelte';
	import QueryChips from '$lib/components/query-chips.svelte';
	import SaveSmartCollectionDialog from '$lib/components/save-smart-collection-dialog.svelte';
	import SmartConditions from '$lib/components/smart-conditions.svelte';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { conditionNumbers, queryKey, type BuilderError } from '$lib/query/builder';
	import { parseQuery } from '$lib/query/codec';
	import { ConnectionLookups } from '$lib/query/connection-lookups.svelte';
	import { buildCatalogue, summaryLookup, type SavedField } from '$lib/query/fields';
	import {
		FILTER_PARAM,
		INVALID_LINK_MESSAGE,
		createFilterWriter,
		readFilter,
		withFilter
	} from '$lib/query/items-page';
	import type { PageResult } from '$lib/paging';
	import { PagedList, type PageRequest } from '$lib/paged-list.svelte';
	import {
		SAVED_SORT,
		SORT_CHOICES,
		nodeSortParams,
		sortChoiceByValue
	} from '$lib/query/sort-choices';
	import {
		NARROW_TOO_LARGE_MESSAGE,
		linkedBlockReason,
		linkedNarrow,
		locateInCombined,
		narrowFilterCount,
		narrowedBarText,
		narrowedMarks,
		needsNarrowing,
		combineWithSaved,
		saveBlockReason,
		updateConfirmation
	} from '$lib/query/narrow';
	import { SearchError, type SearchWarning } from '$lib/query/search';
	import {
		combine,
		countConditions,
		emptyQuery,
		removeAt,
		searchTextTooLong
	} from '$lib/query/tree';
	import { pickEmptyLine } from '$lib/empty-lines';
	import type { Path, Query, SortKey } from '$lib/query/types';
	import { mapWarnings, pathKey, splitDetail } from '$lib/query/warnings';
	import {
		SmartCollectionError,
		describeSaveError,
		connectionCollectionAddress,
		isSmart,
		loadSmartCollection,
		updateDefinition
	} from '$lib/smart-collections';
	import {
		MAX_COLLECTION_NAME_LENGTH,
		addItemsErrorMessage,
		canonicalSlugFor,
		collectionAddress,
		collectionNameLookup,
		collectionRouteParams,
		collectionSaveErrorMessage,
		fetchAllCollections,
		slugPatch,
		slugSaveErrorMessage,
		validateCollectionName
	} from '$lib/collections';
	import AddItemsDialog from '$lib/components/add-items-dialog.svelte';
	import CollectionCount from '$lib/components/collection-count.svelte';
	import CollectionTotals from '$lib/components/collection-totals.svelte';
	import CollectionHistory from '$lib/components/collection-history.svelte';
	import BackButton from '$lib/components/back-button.svelte';
	import SlugField from '$lib/components/slug-field.svelte';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import NodeCard from '$lib/components/node-card.svelte';
	import NodeGridCard from '$lib/components/node-grid-card.svelte';
	import BulkLinkDialog from '$lib/components/bulk-link-dialog.svelte';
	import BulkToolbar from '$lib/components/bulk-toolbar.svelte';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import { listedIds, smartIds } from '$lib/gather-ids';
	import { Cable } from '@lucide/svelte';
	import { auth } from '$lib/auth.svelte.js';
	import { itemCount } from '$lib/bulk-actions';
	import { PendingDeletes } from '$lib/pending-deletes.svelte';
	import { Selection } from '$lib/selection.svelte';
	import { leavesPage, SELECTION_FULL_MESSAGE } from '$lib/bulk-actions';
	import SurpriseButton from '$lib/components/surprise-button.svelte';
	import {
		homeCollectionIds,
		homeToggleBlocked,
		toggleHomeCollection
	} from '$lib/home-collections';
	import { offlineController } from '$lib/offline.svelte.js';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import NotFound from '$lib/components/not-found.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { SearchField } from '$lib/components/ui/search-field/index.js';
	import * as Item from '$lib/components/ui/item/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { Textarea } from '$lib/components/ui/textarea/index.js';
	import { delayedLoading } from '$lib/delayed-loading.svelte.js';
	import {
		EXAMPLE_FILTER_LABELS,
		loadExampleIds,
		readExampleFilter,
		visibleItems,
		writeExampleFilter,
		type ExampleFilter
	} from '$lib/examples';
	import type { AttributesSchema } from '$lib/schema-types';
	import { effectiveSchema } from '$lib/node-types';
	import { groupByFamily, typeNames } from '$lib/type-names';
	import { appearanceOf, cardLookOf, showsSourcePicture } from '$lib/type-inheritance';
	import { closeMatch, connectionMatchOf, matchContext } from '$lib/search-context';

	const EMPTY_LINES = [
		'This collection is quiet... too quiet.',
		'Empty for now. Plenty of room to boldly collect.',
		'Room for a first arrival.',
		'Nothing on display. Make it so.',
		'Space reserved for something rather special.'
	];
	// Hashed from the path, so each collection keeps its own line for the session.
	const emptyLine = $derived(pickEmptyLine(EMPTY_LINES, page.url.pathname));

	const PAGE_SIZE = 50;

	// What the items are read for: the collection (the smart one, to run its search), the box and
	// the type select, the order for this view and, for a smart collection, the saved search and
	// the page's own narrowing.
	type CollectionRead = {
		id: string;
		smart: CollectionResponse | null;
		search: string;
		type: string;
		sort: SortKey[] | undefined;
		adhoc: Query;
		basics: { q: string; type: string | null };
		storedQuery: Query | null;
	};
	const SMART_EXPLANATION = 'Items are added automatically by the conditions.';
	const EDIT_CONDITIONS_DESCRIPTION =
		'Change the saved conditions, then choose Save. Cancel discards your changes.';

	// The address segment: an id or a slug. Item queries need the canonical id.
	const collectionId = $derived(page.params.id ?? '');

	let collection = $state<CollectionResponse | null>(null);
	const onHome = $derived(collection !== null && homeCollectionIds().includes(collection.id));
	// Why "Show on Home" can't be used now (offline, or Home is full), or null.
	const homeBlocked = $derived(collection ? homeToggleBlocked(collection.id) : null);
	const canonicalId = $derived(collection?.id ?? '');
	let headerLoading = $state(true);
	let notFound = $state(false);
	let loadFailed = $state(false);

	let itemTypes = $state<NodeTypeResponse[]>([]);
	let fetchSeq = 0;
	// Both kinds of collection read a page at a time through the server's cursor: a manual one
	// from the item list route, a smart one from the search (`readItems`).
	const list = new PagedList<NodeResponse, CollectionRead>(readItems);
	const items = $derived(list.rows);
	// The search the rows shown came from: the old one while a new one is still running, and
	// none when the text was too long to apply.
	const rowsQ = $derived.by(() => {
		const read = list.rowsFor;
		const text = read?.search ?? '';
		return read?.smart && searchTextTooLong(text) ? '' : text;
	});
	const loading = $derived(list.loading);
	const hasMore = $derived(list.hasMore);
	// The first page of results has arrived; the exact count waits for it.
	const firstPageLoaded = $derived(!list.loading || list.loadingMore);
	// A later page that would not load: the list's foot says so and offers Try again (#588).
	const pageFailed = $derived(list.nextFailed);
	const itemsFailed = $derived(list.failed);
	// Nothing is being read until the collection is known, which is not yet.
	list.clear();
	let collectionSeq = 0;
	let searchInput = $state('');
	let q = $state('');
	let selectedType = $state('');
	let viewMode = $state<ViewMode>(readViewMode());
	// Null where an administrator has turned maps off: a map chosen before then shows as the list.
	let tiles = $state<MapTilesResponse | null>();
	void mapSource().then((found) => (tiles = found));
	const mapMode = $derived(viewMode === 'map' && tiles !== null);
	const timelineMode = $derived(viewMode === 'timeline');
	// Those two show what matches their own way; these are for the rows of a list.
	const listMode = $derived(!mapMode && !timelineMode);
	let exampleCollectionIds = $state<ReadonlySet<string>>(new Set());
	let exampleItemIds = $state<ReadonlySet<string>>(new Set());
	let exampleFilter = $state<ExampleFilter>(readExampleFilter());
	const showExampleFilter = $derived(exampleItemIds.size > 0 || exampleFilter !== 'all');
	const shownItems = $derived(visibleItems(items, exampleItemIds, exampleFilter));

	// Bulk selection: kept across searches and filters, ended on leaving or switching collection.
	const selection = new Selection({ onlimit: () => toast.info(SELECTION_FULL_MESSAGE) });
	const pendingDeletes = new PendingDeletes();
	const canSelect = $derived(auth.can('graph:item:write'));
	const rows = $derived(shownItems.filter((item) => !pendingDeletes.hidden.has(item.id)));
	const rowIds = $derived(rows.map((item) => item.id));
	let bulkRemoving = $state(false);

	function pick(id: string) {
		selection.enter();
		selection.toggle(id);
	}

	beforeNavigate((nav) => {
		// Leaving commits a delete still inside its Undo window (§14); a search or filter change
		// only rewrites this page's URL, so it must not.
		if (leavesPage(nav)) void pendingDeletes.flushAll();
	});
	const exampleFilters = Object.keys(EXAMPLE_FILTER_LABELS) as ExampleFilter[];

	// Smart collections: the kind decides how results load, so nothing loads until it is known.
	const collectionKind = $derived(collection ? collection.kind : null);
	const smart = $derived(collection ? isSmart(collection) : false);
	let linkingAll = $state(false);
	// The order for this view only (`?sort=`). A manual collection's route sorts it; a smart one is
	// searched in that order in place of the one it saved. It is never saved with the collection.
	const sortChoice = $derived(sortChoiceByValue(page.url.searchParams.get('sort')));
	const sortValue = $derived(sortChoice?.value ?? (smart ? SAVED_SORT : SORT_CHOICES[0].value));
	// No choice, or oldest first, is the plain list, in creation order.
	const inCreationOrder = $derived(!sortChoice || sortChoice.sort.length === 0);
	const storedQuery = $derived(collection && smart ? parseQuery(collection.definition) : null);
	const unreadable = $derived(smart && storedQuery === null);
	// Read the relationships and linked item names the saved and extra conditions name.
	$effect(() => {
		connections.ensureFor(storedQuery);
		connections.ensureFor(adhoc);
	});
	let smartWarnings = $state<SearchWarning[]>([]);
	let typesLoaded = $state(false);
	let itemFields = $state<ItemField[] | null>(null);
	let savedFields = $state<SavedField[] | null>(null);
	let conditionsOpen = $state(false);
	let wasConditionsOpen = false;
	let draft = $state<Query | null>(null);
	let conditionsSaving = $state(false);
	let conditionsError = $state<BuilderError | null>(null);
	const catalogue = $derived(buildCatalogue(itemTypes, typesLoaded, itemFields, savedFields));
	let collectionsFailed = $state(false);
	let allCollections = $state<CollectionListEntry[] | null>(null);
	const connections = new ConnectionLookups();
	const lookup = $derived(
		summaryLookup(catalogue, collectionNameLookup(allCollections), connections.summary)
	);
	const builderQuery = $derived(draft ?? storedQuery ?? emptyQuery());

	// Ad-hoc narrowing of a smart collection: filters (`?f=`), search (`?q=`) and type (`?type=`)
	// live in the URL and are ANDed onto the saved conditions. The saved definition is untouched.
	const adhocState = $derived(
		smart
			? readFilter(page.url.searchParams.get(FILTER_PARAM))
			: { query: emptyQuery(), invalid: false }
	);
	const adhoc = $derived(adhocState.query);
	const adhocKey = $derived(queryKey(adhoc));
	const adhocCount = $derived(countConditions(adhoc));
	const basics = $derived({ q, type: selectedType || null });
	// What the map shows: a smart collection's own search, or a manual one's members, narrowed.
	const mapQuery = $derived(
		smart
			? combineWithSaved(storedQuery ?? emptyQuery(), adhoc, basics)
			: combine(
					{
						...emptyQuery(),
						where: { op: 'and', children: [{ kind: 'collection', mode: 'any', in: [canonicalId] }] }
					},
					basics
				)
	);
	const narrowCount = $derived(narrowFilterCount(adhoc, basics));
	const narrowed = $derived(smart && storedQuery !== null && needsNarrowing(adhoc, basics));
	const storedKey = $derived(storedQuery ? queryKey(storedQuery) : '');
	const combinedQuery = $derived(combineWithSaved(storedQuery ?? emptyQuery(), adhoc, basics));
	const blockReason = $derived(
		narrowed && storedQuery ? saveBlockReason(storedQuery, adhoc, basics) : null
	);
	// "Save as new, linked": `in collection <this>` plus the filters, search text and type.
	const linkedQuery = $derived(linkedNarrow(canonicalId, adhoc, basics));
	// The connections map of what is shown here, or of all of it when that is too much for a link.
	const connectionsMapParams = $derived(
		withFilter(new URLSearchParams(), {
			...(linkedQuery ?? linkedNarrow(canonicalId, emptyQuery()) ?? emptyQuery()),
			sort: []
		}).toString()
	);
	const linkedReason = $derived(linkedBlockReason(canonicalId, adhoc, basics));
	// A manual collection narrows by search text and type only, and offers only the linked save.
	const manualNarrowed = $derived(
		!!collection && !smart && (q.trim() !== '' || selectedType !== '')
	);
	const manualBarText = $derived(
		narrowedBarText(narrowFilterCount(emptyQuery(), basics), null, {
			count: collection?.item_count ?? 0,
			capped: collection?.item_count_capped ?? false
		})
	);
	let narrowedTotal = $state<{ total: number; capped: boolean } | null>(null);
	// The end-of-list count. A smart collection reports a figure for everything it matched, so it
	// cannot stand for a list the Examples filter has hidden rows from: there the rows are counted.
	const countableTotal = $derived(
		narrowedTotal && !narrowedTotal.capped && shownItems.length === items.length
			? narrowedTotal.total
			: null
	);
	let searchWarnings = $state<SearchWarning[]>([]);
	let tooLarge = $state(false);
	let adhocError = $state<BuilderError | null>(null);
	let filtersOpen = $state(false);
	let filtersFocus = $state<Path | null>(null);
	let saveOpen = $state(false);
	let linkedOpen = $state(false);
	let updateOpen = $state(false);
	let updating = $state(false);
	let updateError = $state<string | null>(null);
	let filterAnnouncement = $state('');
	// The last search text and type seen in, or written to, the URL
	let appliedQ = '';
	let appliedType = '';
	const savedWarnings = $derived(narrowed ? (collection?.warnings ?? []) : smartWarnings);
	const sortWarned = $derived(mapWarnings(savedWarnings).sort);
	const adhocMarks = $derived(
		narrowed && storedQuery
			? narrowedMarks(searchWarnings, storedQuery, adhoc, basics)
			: { conditions: new Set<string>(), messages: new Map<string, string>(), sort: false }
	);
	const savedMarks = $derived(mapWarnings(savedWarnings));
	const barText = $derived(
		narrowedBarText(narrowCount, tooLarge || adhocError ? null : narrowedTotal, {
			count: collection?.item_count ?? 0,
			capped: collection?.item_count_capped ?? false
		})
	);
	const adhocErrorText = $derived.by(() => {
		if (!adhocError) return '';
		const n = adhocError.path ? conditionNumbers(adhoc).get(pathKey(adhocError.path)) : undefined;
		return n ? `Condition ${n}: ${adhocError.message}` : adhocError.message;
	});

	let editOpen = $state(false);
	let editName = $state('');
	let editSlug = $state('');
	let slugError = $state<string | null>(null);
	let regenerating = $state(false);
	let editDescription = $state('');
	let editTouched = $state(false);
	let saving = $state(false);
	let saveError = $state<string | null>(null);
	let editTrigger: HTMLElement | null = null;
	let conditionsTrigger: HTMLElement | null = null;

	let removingId = $state<string | null>(null);
	let addOpen = $state(false);
	let addTrigger: HTMLElement | null = null;
	let headerAddButton = $state<HTMLElement | null>(null);
	const typeName = $derived(typeNames(itemTypes));
	const typeLabels = $derived(
		Object.fromEntries(itemTypes.map((t) => [t.slug, typeName.path(t.slug)]))
	);
	// The types this collection holds, with counts. Untyped items are a row with no slug.
	let typeCounts = $state<NodeTypeCountResponse[]>([]);
	// One row is nothing to choose between, unless a type is already selected (say from a link).
	const showTypeFilter = $derived(typeCounts.length > 1 || selectedType !== '');
	const typeOptions = $derived.by(() => {
		const options = typeCounts
			.filter((row) => row.type !== null)
			.map((row) => ({ slug: row.type as string, count: row.count as number | null }));
		// A selected type the collection has none of stays, so it can be cleared.
		if (selectedType && !options.some((o) => o.slug === selectedType)) {
			options.push({ slug: selectedType, count: null });
		}
		return options;
	});
	// The filter's rows, a parent and its subtypes grouped under the parent's name. Choosing the
	// parent includes its subtypes, so its row is "All …" with the whole family's count.
	const typeOptionGroups = $derived(
		groupByFamily(typeOptions, itemTypes).map((group) => {
			const total = group.options.reduce((sum, o) => sum + (o.count ?? 0), 0);
			return {
				heading: group.heading,
				options: group.options.map((o) => ({
					slug: o.slug,
					label: o.isParent ? `All ${typeName.short(o.slug)}` : typeName.short(o.slug),
					count: o.isParent && o.count !== null ? total : o.count
				}))
			};
		})
	);
	let typeCountsSeq = 0;

	async function loadTypeCounts(id: string) {
		if (!id) return;
		const seq = ++typeCountsSeq;
		const result = await countNodeTypes({ query: { collection: id } });
		// A failed count leaves the last good one in place; the filter is only a convenience.
		if (seq === typeCountsSeq && result.data) typeCounts = result.data;
	}

	let confirmDelete = $state(false);
	let deleting = $state(false);
	let exporting = $state(false);

	/** Show on Home or take off it: applies at once, and flips back if it can't be saved. */
	async function toggleOnHome() {
		if (!collection) return;
		const shown = !onHome;
		const outcome = await toggleHomeCollection(collection.id);
		if (outcome.ok) toast.success(shown ? 'Shown on Home' : 'Removed from Home');
		else toast.error(outcome.message);
	}

	function handleShare() {
		if (!collection) return;
		// The view as it is now (search, type, filter, sort), so the link opens what is on screen.
		const url = absoluteUrl(resolve(collectionAddress(collection, page.url)));
		void shareLinkWithFeedback({ title: collection.name, url });
	}

	let exportRequest = $state.raw<ExportRequest | null>(null);
	let exportOptions = $state<CollectionExportOptionsResponse | null>(null);

	/** Save the collection, with its items when it is a manual one, as a file to import again. */
	async function handleExport() {
		if (!collection || exporting) return;
		// A smart collection can go as its conditions or as what it holds now, so ask which.
		if (smart) {
			exporting = true;
			const result = await getCollectionExportOptions({ path: { collection_id: collection.id } });
			exporting = false;
			if (result.error || !result.data) {
				toast.error("Couldn't export", { description: errorMessage(result.error) });
				return;
			}
			exportOptions = result.data;
			return;
		}
		exportAs('definition');
	}

	function exportAs(as: 'definition' | 'snapshot') {
		if (!collection || exporting) return;
		exportOptions = null;
		const ids = [collection.id];
		exportRequest = {
			body: as === 'snapshot' ? { snapshot_collection_ids: ids } : { collection_ids: ids },
			name: collection.name
		};
	}

	let deleteTrigger: HTMLElement | null = null;

	const nameHint = $derived(validateCollectionName(editName));
	const showNameHint = $derived(editTouched && nameHint !== null);
	// The server rebuilds the slug from the saved name, so an unsaved rename must be saved first
	const nameUnsaved = $derived(collection !== null && editName.trim() !== collection.name);

	// §13a: don't flash a skeleton for loads under 300ms
	const loadingDisplay = delayedLoading();
	$effect(() => {
		loadingDisplay.set(loading || headerLoading);
	});

	function setExampleFilter(filter: ExampleFilter) {
		exampleFilter = filter;
		writeExampleFilter(filter);
	}

	$effect(() => {
		void loadExampleIds().then((ids) => {
			exampleItemIds = ids.items;
			exampleCollectionIds = ids.collections;
		});
	});

	$effect(() => {
		const id = canonicalId;
		untrack(() => void loadTypeCounts(id));
	});

	$effect(() => {
		void fetchAllNodeTypes().then((types) => {
			if (types) itemTypes = types;
			typesLoaded = true;
		});
	});

	// Shares the items page's view preference
	$effect(() => writeViewMode(viewMode));

	function chooseView(mode: ViewMode) {
		// The map has nothing to tick.
		if (mode === 'map' || mode === 'timeline') selection.exit();
		viewMode = mode;
	}

	$effect(() => {
		const value = searchInput;
		const timer = setTimeout(() => {
			if (value === q || leavingPage()) return;
			q = value;
		}, 300);
		return () => clearTimeout(timer);
	});

	function setSort(value: string) {
		const params = new SvelteURLSearchParams(page.url.searchParams);
		const fallback = smart ? SAVED_SORT : SORT_CHOICES[0].value;
		if (value === fallback) params.delete('sort');
		else params.set('sort', value);
		navigateWith(params, true);
	}

	function selectType(slug: string) {
		if (slug === selectedType) return;
		selectedType = slug;
	}

	function schemaOf(slug: string | null | undefined): AttributesSchema | null {
		return effectiveSchema(itemTypes.find((t) => t.slug === slug));
	}

	/**
	 * Take a collection the server has just saved as the page's. A read begun before the save
	 * would land after it with the old answer and put the old values back (a description just
	 * emptied, a name just changed), so reads still on their way are dropped.
	 */
	function adopt(saved: CollectionResponse) {
		collectionSeq += 1;
		collection = saved;
	}

	// The star shows at once and goes back if the change is refused. Only the person's own flag
	// changes, so it never moves the collection's last-changed time.
	async function toggleFavourite() {
		if (!collection) return;
		const id = collection.id;
		const next = !collection.favourite;
		collection = { ...collection, favourite: next };
		const result = await updateCollection({
			path: { collection_id: id },
			body: { favourite: next }
		});
		if (result.error || !result.data) {
			if (collection?.id === id) collection = { ...collection, favourite: !next };
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		adopt(result.data);
	}

	// `id` is the address segment on the first load, then always the canonical id, so the ETag
	// cache key is `/collection/<uuid>` for every later call. `quiet` keeps the skeleton away.
	// An undo may have changed the collection and its items, so both are read again.
	function refreshAfterUndo(canonicalId: string) {
		void loadCollection(canonicalId, true);
		reloadItems();
	}

	async function loadCollection(id: string, quiet = false) {
		const seq = ++collectionSeq;
		if (!quiet) headerLoading = true;
		notFound = false;
		loadFailed = false;
		const result = await getCollection({ path: { collection_id: id } });
		if (seq !== collectionSeq) return;
		if (id !== collectionId && id !== collection?.id) {
			headerLoading = false;
			return;
		}
		if (result.response?.status === 404) {
			notFound = true;
			collection = null;
		} else if (result.error || !result.data) {
			// A background reload that fails leaves the page as it was
			if (!quiet) {
				loadFailed = true;
				collection = null;
			}
		} else if (result.data.kind === 'connections') {
			// A collection of connections is read on the Connections page, with its search as the filter.
			headerLoading = false;
			void goto(resolve(connectionCollectionAddress(result.data) as '/'), { replaceState: true });
			return;
		} else {
			collection = result.data;
			showCanonicalAddress(result.data);
			// Reload once by id so later ETags are keyed by id, not by the slug just used
			if (id !== result.data.id) void loadCollection(result.data.id, true);
		}
		headerLoading = false;
	}

	// Replaces an id (or an old slug) in the address with the slug, without a history entry.
	function showCanonicalAddress(loaded: CollectionResponse) {
		if (canonicalSlugFor(collectionId, loaded) === null) return;
		// Same collection under its new slug: an open dialog (Regenerate) stays open.
		staysOnPage();
		void goto(resolve(collectionAddress(loaded, page.url)), {
			replaceState: true,
			keepFocus: true,
			noScroll: true
		});
	}

	function navigateWith(params: URLSearchParams, replace: boolean) {
		if (!collection) return;
		const search = params.toString();
		const address = collectionAddress(collection, {
			search: search ? `?${search}` : '',
			hash: page.url.hash
		});
		void goto(resolve(address), { replaceState: replace, keepFocus: true, noScroll: true });
	}

	const writer = createFilterWriter((next: Query, replace: boolean) =>
		navigateWith(withFilter(page.url.searchParams, next), replace)
	);
	$effect(() => () => writer.cancel());

	$effect(() => {
		if (!adhocState.invalid) return;
		untrack(() => {
			toast.error(INVALID_LINK_MESSAGE);
			const params = new SvelteURLSearchParams(page.url.searchParams);
			params.delete(FILTER_PARAM);
			navigateWith(params, true);
		});
	});

	// The search box and the type select follow the URL (Back, a shared link) and write to it, for
	// manual collections too, so Back from an item returns to the same narrowed list.
	$effect(() => {
		const urlQ = page.url.searchParams.get('q') ?? '';
		const urlType = page.url.searchParams.get('type') ?? '';
		untrack(() => {
			if (urlQ !== appliedQ) {
				appliedQ = urlQ;
				if (urlQ !== q) {
					q = urlQ;
				}
				searchInput = urlQ;
			}
			if (urlType !== appliedType) {
				appliedType = urlType;
				if (urlType !== selectedType) {
					selectedType = urlType;
				}
			}
		});
	});

	$effect(() => {
		const nextQ = q;
		const nextType = selectedType;
		untrack(() => {
			if (nextQ === appliedQ && nextType === appliedType) return;
			appliedQ = nextQ;
			appliedType = nextType;
			const params = new SvelteURLSearchParams(page.url.searchParams);
			if (nextQ) params.set('q', nextQ);
			else params.delete('q');
			if (nextType) params.set('type', nextType);
			else params.delete('type');
			navigateWith(params, true);
		});
	});

	function openFilters(focus: Path | null) {
		filtersFocus = focus;
		writer.startSession();
		filtersOpen = true;
	}

	$effect(() => {
		if (!filtersOpen) writer.flush();
	});

	function removeFilter(path: Path, text: string) {
		writer.startSession();
		writer.write(removeAt(adhoc, path));
		filterAnnouncement = `Filter removed: ${text}.`;
	}

	function clearAdhocFilters() {
		writer.startSession();
		writer.write(emptyQuery());
		filterAnnouncement = 'Filters cleared.';
	}

	// Back to the saved view: drops the filters, the search text and the type.
	function clearNarrowing() {
		writer.cancel();
		const params = new SvelteURLSearchParams(page.url.searchParams);
		for (const key of [FILTER_PARAM, 'q', 'type']) params.delete(key);
		appliedQ = '';
		appliedType = '';
		searchInput = '';
		q = '';
		selectedType = '';
		navigateWith(params, false);
		filterAnnouncement = 'Showing the saved conditions only.';
	}

	// Quiet on failure: only the collection picker says so.
	async function loadCollections() {
		collectionsFailed = false;
		const all = await fetchAllCollections({ counts: false });
		allCollections = all;
		collectionsFailed = all === null;
	}

	function clearManualNarrowing() {
		list.clear();
		searchInput = '';
		q = '';
		selectedType = '';
	}

	function savedAsNew(created: CollectionResponse) {
		void goto(resolve('/collections/[id]', collectionRouteParams(created)));
	}

	function openUpdate() {
		updateError = null;
		updateOpen = true;
	}

	async function confirmUpdate() {
		if (!collection || updating) return;
		const id = collection.id;
		const definition = combinedQuery;
		updating = true;
		updateError = null;
		try {
			const updated = await updateDefinition(id, definition);
			if (id !== collection?.id) return;
			adopt(updated);
			updateOpen = false;
			clearNarrowing();
			toast.success('Collection updated');
		} catch (e) {
			if (!(e instanceof SmartCollectionError)) throw e;
			updateError = describeSaveError(e, definition);
			if (e.status === 412) void loadCollection(id, true);
		} finally {
			updating = false;
		}
	}

	function handleUpdateOpenChange(open: boolean) {
		if (!open && updating) return;
		updateOpen = open;
	}

	$effect(() => {
		const id = collectionId;
		if (!id) return;
		// Already showing this collection (the address just became its slug)
		const loaded = untrack(() => collection);
		if (loaded && (loaded.slug === id || loaded.id === id)) return;
		untrack(() => {
			selection.exit();
			collection = null;
			list.clear();
			// Start from what the address holds, so Back to a narrowed list keeps its search and type.
			const urlQ = page.url.searchParams.get('q') ?? '';
			const urlType = page.url.searchParams.get('type') ?? '';
			q = urlQ;
			searchInput = urlQ;
			selectedType = urlType;
			appliedQ = urlQ;
			appliedType = urlType;
		});
		void loadCollection(id);
	});

	// What the list is read for: the collection, the box and the type select, the order for this
	// view and, for a smart collection, its saved search with the page's own narrowing.
	const readParams = (): CollectionRead => ({
		id: canonicalId,
		smart: collection && smart ? collection : null,
		search: q,
		type: selectedType,
		sort: sortChoice?.sort,
		adhoc,
		basics,
		storedQuery
	});

	function reloadItems() {
		void list.load(readParams(), { keepRows: true });
	}

	// Coming back online, or Retry in the banner, reloads a collection that had failed.
	$effect(() => {
		void offlineController.retryCount;
		untrack(() => {
			if (loadFailed && collectionId) void loadCollection(collectionId);
			else if (itemsFailed) void list.retry();
		});
	});

	async function readItems({
		after,
		params
	}: PageRequest<CollectionRead>): Promise<PageResult<NodeResponse>> {
		const seq = ++fetchSeq;
		// A newer read has started: the list drops this one, and so must what it would set here.
		const current = () => seq === fetchSeq;
		const more = after !== undefined;
		if (!params.smart) {
			const result = await listNodes({
				query: {
					after,
					limit: PAGE_SIZE,
					q: params.search || undefined,
					type: params.type || undefined,
					collection: params.id,
					...nodeSortParams(params.sort ?? [])
				}
			});
			if (result.response?.status === 404) {
				if (current()) notFound = true;
				return { data: [], cursor: null };
			}
			return result;
		}
		if (!more) tooLarge = false;
		try {
			const result = await loadSmartCollection(params.smart, {
				cursor: after ?? null,
				limit: PAGE_SIZE,
				narrow: { adhoc: params.adhoc, basics: params.basics },
				sort: params.sort
			});
			if (current()) {
				smartWarnings = result.warnings;
				searchWarnings = result.searchWarnings;
				tooLarge = result.tooLarge;
				adhocError = null;
				narrowedTotal = { total: result.total, capped: result.totalCapped };
			}
			return { data: result.items, cursor: result.nextCursor, total: result.total };
		} catch (e) {
			if (
				e instanceof SearchError &&
				e.detail !== null &&
				(e.status === 400 || e.status === 422) &&
				params.storedQuery
			) {
				if (current()) {
					const { target, message } = splitDetail(e.detail);
					const at =
						target && 'where' in target
							? locateInCombined(target.where, params.storedQuery, params.adhoc, params.basics)
							: null;
					adhocError = { message, path: at?.part === 'adhoc' ? at.path : null };
				}
				return { data: [], cursor: null, total: null };
			}
			// A page that would not load is the list's failure: the first page, or a later one the
			// foot offers Try again for (#588).
			return { error: e };
		}
	}

	$effect(() => {
		const id = canonicalId;
		const kind = collectionKind;
		// Refetch when the search, the type, the filters, the order or the saved conditions change
		void [q, selectedType, adhocKey, storedKey, sortChoice?.value];
		if (!id || !kind) return;
		untrack(() => reloadItems());
	});

	$effect(() => {
		if (!smart) return;
		void loadCollections();
	});

	$effect(() => {
		if (!smart) return;
		void fetchItemFields().then((fields) => {
			itemFields = fields;
		});
		void fetchSavedFields().then((fields) => {
			savedFields = fields;
		});
	});

	/** Saves the edited conditions; true when there is nothing left to save. */
	async function commitConditions(): Promise<boolean> {
		const next = draft;
		if (!next || !collection) return true;
		if (conditionsSaving) return false;
		if (storedQuery && queryKey(next) === queryKey(storedQuery)) return true;
		const id = collection.id;
		conditionsSaving = true;
		try {
			const updated = await updateDefinition(id, next);
			if (id !== collection?.id) return false;
			adopt(updated);
			list.clear();
			toast.success('Conditions saved');
			return true;
		} catch (e) {
			if (!(e instanceof SmartCollectionError)) throw e;
			const where = e.target && 'where' in e.target ? e.target.where : null;
			conditionsError = { message: e.message, path: where };
			if (e.status === 412) void loadCollection(id, true);
			return false;
		} finally {
			conditionsSaving = false;
		}
	}

	async function saveConditions() {
		if (await commitConditions()) conditionsOpen = false;
	}

	function openConditions(event?: MouseEvent) {
		if (event) conditionsTrigger = event.currentTarget as HTMLElement;
		conditionsOpen = true;
	}

	// Closing the panel any way but Save discards the edits.
	$effect(() => {
		const open = conditionsOpen;
		if (wasConditionsOpen && !open) {
			untrack(() => {
				draft = null;
				conditionsError = null;
				void tick().then(() => conditionsTrigger?.focus());
			});
		}
		wasConditionsOpen = open;
	});

	function openAdd(event: MouseEvent) {
		addTrigger = event.currentTarget as HTMLElement;
		addOpen = true;
	}

	function handleAddOpenChange(open: boolean) {
		addOpen = open;
		if (!open) {
			void tick().then(() => {
				// The empty-state button disappears once items are added
				(addTrigger?.isConnected ? addTrigger : headerAddButton)?.focus();
			});
		}
	}

	function refreshAfterChange() {
		void loadCollection(canonicalId, true);
		reloadItems();
		void loadTypeCounts(canonicalId);
	}

	async function reloadList() {
		list.clear();
		reloadItems();
		void loadCollection(canonicalId, true);
		void loadTypeCounts(canonicalId);
	}

	async function removeSelected() {
		if (bulkRemoving || !collection) return;
		const id = collection.id;
		const name = collection.name;
		const ids = [...selection.ids];
		bulkRemoving = true;
		const result = await removeItemsFromCollection({
			path: { collection_id: id },
			body: { item_ids: ids }
		});
		bulkRemoving = false;
		if (result.error) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		selection.clear();
		toast.success(`Removed ${itemCount(ids.length)} from ${name}`);
		await reloadList();
	}

	async function handleRemove(item: NodeResponse) {
		if (removingId !== null || !collection) return;
		const id = collection.id;
		const collectionName = collection?.name ?? 'collection';
		const searchAtRemoval = q;
		const typeAtRemoval = selectedType;
		const index = shownItems.findIndex((i) => i.id === item.id);
		const neighbour = shownItems[index + 1] ?? shownItems[index - 1];
		removingId = item.id;
		const result = await removeItemFromCollection({
			path: { collection_id: id, item_id: item.id }
		});
		removingId = null;
		if (result.error) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		if (id !== collection?.id) return;
		list.rows = list.rows.filter((i) => i.id !== item.id);
		// A read already on its way (a filter or search just changed) was made before the
		// removal and would put the item back when it lands; read again instead, so it is dropped.
		if (list.loading) reloadItems();
		void loadCollection(id, true);
		void loadTypeCounts(id);
		void tick().then(() => {
			const next = neighbour
				? document.querySelector<HTMLElement>(`[data-remove-id="${neighbour.id}"]`)
				: null;
			(next ?? headerAddButton)?.focus();
		});
		toast.success(`Removed from ${collectionName}`, {
			duration: 5000,
			action: {
				label: 'Undo',
				onClick: () => void undoRemove(id, item, searchAtRemoval, typeAtRemoval)
			}
		});
	}

	async function undoRemove(
		id: string,
		item: NodeResponse,
		searchAtRemoval: string,
		typeAtRemoval: string
	) {
		const result = await addItemsToCollection({
			path: { collection_id: id },
			body: { item_ids: [item.id] }
		});
		if (result.error) {
			toast.error(addItemsErrorMessage(result.response?.status));
			return;
		}
		if (id !== collection?.id) return;
		void loadCollection(id, true);
		// Another order has no place to put it back by hand: read the list again.
		if (!inCreationOrder) {
			reloadItems();
			return;
		}
		// Restore in id order, unless it belongs on a page that has not loaded yet
		const last = items.at(-1);
		const beyondLoaded = hasMore && last !== undefined && item.id > last.id;
		if (
			searchAtRemoval === q &&
			typeAtRemoval === selectedType &&
			!beyondLoaded &&
			!items.some((i) => i.id === item.id)
		) {
			list.rows = [...list.rows, item].sort((x, y) => (x.id < y.id ? -1 : x.id > y.id ? 1 : 0));
		}
	}

	function openEdit(event: MouseEvent) {
		if (!collection) return;
		editTrigger = event.currentTarget as HTMLElement;
		editName = collection.name;
		editSlug = collection.slug;
		slugError = null;
		editDescription = collection.description ?? '';
		editTouched = false;
		saveError = null;
		editOpen = true;
	}

	function handleEditOpenChange(open: boolean) {
		if (!open && (saving || regenerating)) return;
		editOpen = open;
		if (!open) void tick().then(() => editTrigger?.focus());
	}

	async function handleEditSubmit(event: SubmitEvent) {
		event.preventDefault();
		editTouched = true;
		if (nameHint !== null || saving || !collection) return;
		if (regenerating) return;
		const id = collection.id;
		saving = true;
		saveError = null;
		slugError = null;
		const slugChange = slugPatch(collection.slug, editSlug);
		const result = await updateCollection({
			path: { collection_id: id },
			body: { name: editName.trim(), description: editDescription.trim(), ...slugChange }
		});
		saving = false;
		if (result.response?.status === 412) {
			saveError = 'This collection was changed elsewhere. Close this and try again.';
			void loadCollection(id, true);
			return;
		}
		if (result.error || !result.data) {
			const status = result.response?.status;
			if (status === undefined) {
				const { title, description } = networkAwareError(result);
				toast.error(title, { description });
			} else if ('slug' in slugChange && (status === 409 || status === 400)) {
				slugError = slugSaveErrorMessage(status, errorMessage(result.error));
			} else {
				saveError = collectionSaveErrorMessage(status);
			}
			return;
		}
		adopt(result.data);
		showCanonicalAddress(result.data);
		handleEditOpenChange(false);
		toast.success('Collection saved');
	}

	async function regenerateSlug() {
		if (regenerating || saving || nameUnsaved || !collection) return;
		const id = collection.id;
		regenerating = true;
		slugError = null;
		saveError = null;
		const result = await updateCollection({
			path: { collection_id: id },
			body: { regenerate_slug: true }
		});
		regenerating = false;
		if (result.response?.status === 412) {
			saveError = 'This collection was changed elsewhere. Close this and try again.';
			void loadCollection(id, true);
			return;
		}
		if (result.error || !result.data) {
			const status = result.response?.status;
			if (status === undefined) {
				const { title, description } = networkAwareError(result);
				toast.error(title, { description });
			} else {
				slugError =
					slugSaveErrorMessage(status, errorMessage(result.error)) ??
					collectionSaveErrorMessage(status);
			}
			return;
		}
		adopt(result.data);
		editSlug = result.data.slug;
		showCanonicalAddress(result.data);
	}

	function openDelete(event: MouseEvent) {
		deleteTrigger = event.currentTarget as HTMLElement;
		confirmDelete = true;
	}

	function handleDeleteOpenChange(open: boolean) {
		if (!open && deleting) return;
		confirmDelete = open;
		if (!open) void tick().then(() => deleteTrigger?.focus());
	}

	async function handleDelete() {
		if (!collection) return;
		deleting = true;
		const result = await deleteCollection({ path: { collection_id: collection.id } });
		if (result.error) {
			deleting = false;
			confirmDelete = false;
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			void tick().then(() => deleteTrigger?.focus());
			return;
		}
		toast.success('Collection deleted');
		await goto(resolve('/collections'));
	}
</script>

<svelte:head>
	<title>{collection ? `${collection.name} - Menagerist` : 'Collection - Menagerist'}</title>
</svelte:head>

<Page width="fluid">
	<BackButton fallback={resolve('/collections')} />

	{#if notFound}
		<NotFound
			heading="Collection not found"
			description="This collection no longer exists."
			backHref={resolve('/collections')}
			backLabel="Back to Collections"
		/>
	{:else if loadFailed}
		<LoadFailed what="this collection" onretry={() => void loadCollection(collectionId)} />
	{:else}
		{#if collection}
			<div class="flex flex-wrap items-start justify-between gap-3">
				<div class="min-w-0">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
						<h1 class="font-heading text-3xl font-semibold tracking-tight break-words">
							{collection.name}
						</h1>
						{#if smart}
							<Badge variant="secondary" class="shrink-0">Smart</Badge>
						{/if}
						{#if exampleCollectionIds.has(collection.id)}
							<Badge variant="outline" class="shrink-0 text-muted-foreground">Example</Badge>
						{/if}
					</div>
					{#if collection.description}
						<p class="mt-1 whitespace-pre-line text-muted-foreground">
							{collection.description}
						</p>
					{/if}
					<CollectionCount {collection} ready={firstPageLoaded} />
					<CollectionTotals
						{collection}
						{catalogue}
						typeSlugs={typeCounts.flatMap((t) => (t.type === null ? [] : [t.type]))}
						onchange={adopt}
					/>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					{#if smart}
						{#if !unreadable}
							<IconButton
								bind:ref={headerAddButton}
								label="Edit conditions"
								variant="default"
								onclick={openConditions}
							>
								<SlidersHorizontal />
							</IconButton>
						{/if}
					{:else}
						<IconButton
							bind:ref={headerAddButton}
							label="Add items"
							variant="default"
							onclick={openAdd}
						>
							<Plus />
						</IconButton>
					{/if}
					<SurpriseButton collection={collection.id} />
					<IconButton
						label="Favourite"
						variant={collection.favourite ? 'secondary' : 'outline'}
						aria-pressed={collection.favourite}
						onclick={toggleFavourite}
					>
						<Star class={collection.favourite ? 'fill-current' : ''} />
					</IconButton>
					<IconButton
						label="Show on Home"
						variant={onHome ? 'secondary' : 'outline'}
						aria-pressed={onHome}
						aria-disabled={homeBlocked !== null}
						class={homeBlocked ? 'opacity-50' : undefined}
						onclick={toggleOnHome}
					>
						<HousePlus />
					</IconButton>
					{#if enrichmentSources.on && auth.can('enrichment:source:write')}
						<IconButton
							label="Link whole collection to sources"
							variant="outline"
							onclick={() => (linkingAll = true)}
						>
							<Cable />
						</IconButton>
					{/if}
					<IconButton label="Share" variant="outline" onclick={handleShare}>
						<ShareIcon />
					</IconButton>
					<IconButton label="Edit" variant="outline" onclick={openEdit}>
						<Pencil />
					</IconButton>
					<IconButton label="Export" variant="outline" onclick={handleExport}>
						<Download />
					</IconButton>
					<IconButton label="Delete" variant="outline" onclick={openDelete}>
						<Trash2 />
					</IconButton>
				</div>
			</div>
		{:else if loadingDisplay.show}
			<div class="h-16 animate-pulse rounded-xl bg-muted" aria-hidden="true"></div>
		{/if}

		{#if collection}
			<CollectionHistory
				collectionId={collection.id}
				onchanged={() => refreshAfterUndo(collection!.id)}
			/>
		{/if}

		{#if collection && smart}
			<div class="flex flex-col gap-3">
				<SmartConditions
					definition={collection.definition}
					{lookup}
					warnings={savedWarnings}
					locked
				/>
				<p class="text-sm text-muted-foreground">{SMART_EXPLANATION}</p>
			</div>
		{/if}

		<div class="flex flex-wrap items-center gap-2">
			{#if !unreadable}
				<SearchField
					bind:value={searchInput}
					placeholder="Search this collection…"
					aria-label="Search this collection"
					class="flex-1 basis-full sm:max-w-sm sm:basis-auto"
				/>
			{/if}
			<div class="ml-auto flex flex-wrap items-center justify-end gap-2">
				{#if smart && !unreadable}
					<Button
						variant="outline"
						class="max-sm:h-11"
						aria-haspopup="dialog"
						onclick={() => openFilters(null)}
					>
						<SlidersHorizontal />
						Filter
						{#if adhocCount > 0}
							<Badge class="ml-0.5 h-5 min-w-5 px-1.5 tabular-nums">
								{adhocCount}<span class="sr-only">
									{adhocCount === 1 ? 'condition' : 'conditions'}
								</span>
							</Badge>
						{/if}
					</Button>
				{/if}
				{#if !unreadable && listMode}
					<NativeSelect.Root
						size="sm"
						class="shrink-0 max-sm:[&_select[data-size]]:h-11"
						aria-label="Sort by"
						value={sortValue}
						onchange={(e) => setSort(e.currentTarget.value)}
					>
						{#if smart}
							<NativeSelect.Option value={SAVED_SORT}>As saved</NativeSelect.Option>
						{/if}
						{#each SORT_CHOICES as choice (choice.value)}
							<NativeSelect.Option value={choice.value}>{choice.label}</NativeSelect.Option>
						{/each}
					</NativeSelect.Root>
				{/if}
				{#if showTypeFilter && !unreadable}
					<NativeSelect.Root
						size="sm"
						class="max-sm:[&_select[data-size]]:h-11"
						aria-label="Item type"
						value={selectedType}
						onchange={(e) => selectType(e.currentTarget.value)}
					>
						<NativeSelect.Option value="">All types</NativeSelect.Option>
						{#each typeOptionGroups as group (group.heading ?? '')}
							{#if group.heading}
								<NativeSelect.OptGroup label={group.heading}>
									{#each group.options as option (option.slug)}
										<NativeSelect.Option value={option.slug}>
											{option.label}{option.count === null ? '' : ` (${option.count})`}
										</NativeSelect.Option>
									{/each}
								</NativeSelect.OptGroup>
							{:else}
								{#each group.options as option (option.slug)}
									<NativeSelect.Option value={option.slug}>
										{option.label}{option.count === null ? '' : ` (${option.count})`}
									</NativeSelect.Option>
								{/each}
							{/if}
						{/each}
					</NativeSelect.Root>
				{/if}
				{#if showExampleFilter && listMode}
					<NativeSelect.Root
						size="sm"
						class="max-sm:[&_select[data-size]]:h-11"
						aria-label="Examples"
						value={exampleFilter}
						onchange={(e) => setExampleFilter(e.currentTarget.value as ExampleFilter)}
					>
						{#each exampleFilters as filter (filter)}
							<NativeSelect.Option value={filter}>
								{EXAMPLE_FILTER_LABELS[filter]}
							</NativeSelect.Option>
						{/each}
					</NativeSelect.Root>
				{/if}
				{#if canSelect && rows.length > 0 && listMode}
					<Button
						variant={selection.active ? 'secondary' : 'outline'}
						size="sm"
						class="max-sm:h-11"
						aria-pressed={selection.active}
						onclick={() => (selection.active ? selection.exit() : selection.enter())}
					>
						<ListChecks />
						Select
					</Button>
				{/if}
				{#if !unreadable}
					<ViewToggle mode={mapMode ? 'map' : viewMode} maps={!!tiles} onchange={chooseView} />
				{/if}
				{#if collection && !unreadable}
					<IconButton
						label="Connections map"
						href={resolve(`/explore/connections?${connectionsMapParams}`)}
					>
						<Waypoints aria-hidden="true" />
					</IconButton>
				{/if}
			</div>
		</div>

		{#if smart && !unreadable && (adhocCount > 0 || narrowed)}
			<div class="flex flex-col gap-3">
				{#if adhocCount > 0}
					<QueryChips
						query={adhoc}
						{lookup}
						warned={adhocMarks.conditions}
						warnedMessages={adhocMarks.messages}
						{catalogue}
						onopen={(path) => openFilters(path)}
						onremove={removeFilter}
						onclear={clearAdhocFilters}
					/>
				{/if}
				{#if narrowed}
					<NarrowedBar
						text={barText}
						{blockReason}
						{updating}
						linkedBlockReason={linkedReason}
						onsave={() => (saveOpen = true)}
						onlinked={() => (linkedOpen = true)}
						onupdate={openUpdate}
						onclear={clearNarrowing}
					/>
				{/if}
				{#if adhocError}
					<Alert.Root variant="destructive">
						<TriangleAlert />
						<Alert.Title>This filter can't be used</Alert.Title>
						<Alert.Description>
							{adhocErrorText}
							<Button
								variant="link"
								class="h-auto p-0"
								onclick={() => openFilters(adhocError?.path ?? null)}
							>
								Edit filters
							</Button>
						</Alert.Description>
					</Alert.Root>
				{:else if tooLarge}
					<Alert.Root>
						<TriangleAlert />
						<Alert.Description>{NARROW_TOO_LARGE_MESSAGE}</Alert.Description>
					</Alert.Root>
				{/if}
			</div>
		{/if}
		{#if manualNarrowed}
			<NarrowedBar
				text={manualBarText}
				blockReason={null}
				linkedBlockReason={linkedReason}
				onlinked={() => (linkedOpen = true)}
				onclear={clearManualNarrowing}
			/>
		{/if}
		<p class="sr-only" role="status" aria-live="polite">{filterAnnouncement}</p>

		{#if selection.active}
			<BulkToolbar
				canLink={enrichmentSources.on && auth.can('enrichment:source:write')}
				{selection}
				pending={pendingDeletes}
				visibleIds={rowIds}
				canCollect={auth.can('collections:collection:write')}
				onreload={reloadList}
			>
				{#snippet extra({ disabled })}
					{#if !smart && auth.can('collections:collection:write')}
						<Button
							variant="outline"
							size="sm"
							class="pointer-coarse:h-11"
							disabled={disabled || bulkRemoving}
							onclick={() => void removeSelected()}
						>
							<X />
							Remove from {collection?.name ?? 'collection'}
						</Button>
					{/if}
				{/snippet}
			</BulkToolbar>
		{/if}

		{#if mapMode && collection && !unreadable}
			<ItemsMap
				query={mapQuery}
				type={selectedType || null}
				{catalogue}
				typeName={typeName.short}
				narrowed={q !== '' || selectedType !== '' || adhocCount > 0}
				memory="collection:{collection.id}"
				revision={collection.item_count}
				nothing="Nothing in this collection has a place yet"
				class="h-[calc(100dvh-29rem)] min-h-72 sm:h-[calc(100dvh-20rem)]"
			/>
		{:else if timelineMode && collection && !unreadable}
			<KeptTimeline
				query={mapQuery}
				{itemTypes}
				narrowed={q !== '' || selectedType !== '' || adhocCount > 0}
				nothing="Nothing in this collection has a date yet."
				memory="collection:{collection.id}"
				revision={collection.item_count}
			/>
		{:else}
			{#if loadingDisplay.show && shownItems.length === 0}
				<NodeSkeleton view={viewMode === 'grid' ? 'grid' : 'list'} count={8} />
			{:else if viewMode === 'grid'}
				<div
					data-slot="node-grid"
					class="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-2"
				>
					{#each rows as item (item.id)}
						<div class="relative">
							<NodeGridCard
								{item}
								selectable={selection.active}
								selected={selection.has(item.id)}
								onselect={() => selection.toggle(item.id)}
								onlongpress={canSelect && !selection.active ? () => pick(item.id) : undefined}
								schema={schemaOf(item.type)}
								categoryLabel={itemTypes.find((t) => t.slug === item.type)?.label}
								categoryParent={typeName.parentOf(item.type)?.label}
								typeIcon={appearanceOf(item.type, itemTypes).icon}
								showSourcePicture={showsSourcePicture(item.type, itemTypes)}
								look={cardLookOf(item.type, itemTypes)}
								typeColour={appearanceOf(item.type, itemTypes).colour}
								match={rowsQ
									? (matchContext(item, schemaOf(item.type), rowsQ) ??
										connectionMatchOf(item.matched_connection) ??
										closeMatch(item, rowsQ))
									: null}
								isExample={exampleItemIds.has(item.id)}
							/>
							{#if !smart && !selection.active}
								<button
									type="button"
									onclick={() => void handleRemove(item)}
									disabled={removingId === item.id}
									data-remove-id={item.id}
									aria-label="Remove {item.name} from this collection"
									title="Remove from collection"
									class="absolute top-2 right-2 rounded-full bg-background/90 p-1.5 text-muted-foreground shadow-sm transition-colors after:absolute after:-inset-2.5 after:content-[''] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
								>
									<X class="size-4" />
								</button>
							{/if}
						</div>
					{/each}
				</div>
			{:else}
				<Item.Group class="max-w-5xl">
					{#each rows as item (item.id)}
						<div role="listitem" class="flex items-stretch gap-2">
							<div class="min-w-0 flex-1">
								<NodeCard
									{item}
									selectable={selection.active}
									selected={selection.has(item.id)}
									onselect={() => selection.toggle(item.id)}
									onlongpress={canSelect && !selection.active ? () => pick(item.id) : undefined}
									schema={schemaOf(item.type)}
									categoryLabel={itemTypes.find((t) => t.slug === item.type)?.label}
									categoryParent={typeName.parentOf(item.type)?.label}
									typeIcon={appearanceOf(item.type, itemTypes).icon}
									showSourcePicture={showsSourcePicture(item.type, itemTypes)}
									look={cardLookOf(item.type, itemTypes)}
									typeColour={appearanceOf(item.type, itemTypes).colour}
									match={rowsQ
										? (matchContext(item, schemaOf(item.type), rowsQ) ??
											connectionMatchOf(item.matched_connection) ??
											closeMatch(item, rowsQ))
										: null}
									isExample={exampleItemIds.has(item.id)}
								/>
							</div>
							{#if !smart && !selection.active}
								<button
									type="button"
									onclick={() => void handleRemove(item)}
									disabled={removingId === item.id}
									data-remove-id={item.id}
									aria-label="Remove {item.name} from this collection"
									title="Remove from collection"
									class="relative shrink-0 self-center rounded-md p-2 text-muted-foreground transition-colors after:absolute after:-inset-2 after:content-[''] hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
								>
									<X class="size-4" />
								</button>
							{/if}
						</div>
					{/each}
				</Item.Group>
			{/if}

			{#if itemsFailed}
				<LoadFailed what="the items in this collection" onretry={() => void list.retry()} />
			{:else if items.length > 0 && shownItems.length === 0 && !loading && !hasMore}
				<div class="flex flex-col items-center gap-3 py-12 text-center">
					<EyeOff class="size-10 text-muted-foreground/50" />
					<p class="text-sm text-muted-foreground">
						{#if exampleFilter === 'only'}
							No example items match.
						{:else}
							Everything here is a hidden example. Choose All items to see them.
						{/if}
					</p>
					<Button variant="outline" size="sm" onclick={() => setExampleFilter('all')}>
						Show all items
					</Button>
				</div>
			{:else if items.length === 0 && !loading && !headerLoading && (adhocError || tooLarge)}
				<!-- The notice above says why; there is nothing to list. -->
			{:else if items.length === 0 && !loading && !headerLoading && unreadable}
				<!-- The conditions message above says why; there is nothing to list. -->
			{:else if items.length === 0 && !loading && !headerLoading}
				<div class="flex flex-col items-center gap-3 py-12 text-center">
					{#if narrowed}
						<SearchX class="size-10 text-muted-foreground/50" />
						<div>
							<p class="font-medium">No items match your filters</p>
							<p class="text-sm text-muted-foreground">
								Change a filter, or clear them to see the whole collection.
							</p>
						</div>
						<Button variant="ghost" size="sm" onclick={clearNarrowing}>Clear</Button>
					{:else if smart}
						<SearchX class="size-10 text-muted-foreground/50" />
						<div>
							<p class="font-medium">No items match these conditions</p>
							<p class="text-sm text-muted-foreground">Items appear here as soon as they match.</p>
						</div>
						<Button variant="outline" onclick={openConditions}>
							<SlidersHorizontal class="size-4" />
							Edit conditions
						</Button>
					{:else if q}
						<SearchX class="size-10 text-muted-foreground/50" />
						<div>
							<p class="font-medium">Nothing matched "{q}"</p>
							<p class="text-sm text-muted-foreground">Try a different search term</p>
						</div>
						<Button variant="ghost" size="sm" onclick={() => (searchInput = '')}>
							Clear search
						</Button>
					{:else if selectedType}
						<SearchX class="size-10 text-muted-foreground/50" />
						<div>
							<p class="font-medium">Nothing matched this type</p>
							<p class="text-sm text-muted-foreground">
								No {typeLabels[selectedType] ?? selectedType} items in this collection
							</p>
						</div>
						<Button variant="ghost" size="sm" onclick={() => selectType('')}>Show all types</Button>
					{:else}
						<Library class="size-10 text-muted-foreground/50" />
						<div>
							<p class="font-medium" data-testid="empty-line">{emptyLine}</p>
							<p class="text-sm text-muted-foreground">Add items here, or from any item's page.</p>
						</div>
						<Button onclick={openAdd}>
							<Plus class="size-4" />
							Add items
						</Button>
					{/if}
				</div>
			{/if}

			<ListFoot
				{loading}
				{hasMore}
				failed={pageFailed}
				rows={shownItems.length}
				total={countableTotal}
				noun="item"
				onload={() => void list.loadMore()}
				onretry={() => void list.retry()}
			/>
		{/if}
	{/if}
	{#if collection}
		<BulkLinkDialog
			open={linkingAll}
			gather={smart ? smartIds(collection) : listedIds({ collection: collection.id })}
			onOpenChange={(open) => (linkingAll = open)}
		/>
	{/if}
</Page>

<ResponsiveDialog.Root open={editOpen} onOpenChange={handleEditOpenChange}>
	<ResponsiveDialog.Content title="Edit collection" size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={handleEditSubmit} novalidate>
			<ResponsiveDialog.Body class="space-y-4 px-1">
				<div class="space-y-1.5">
					<Label for="edit-collection-name">Name</Label>
					<Input
						id="edit-collection-name"
						bind:value={editName}
						maxlength={MAX_COLLECTION_NAME_LENGTH}
						required
						autocomplete="off"
						aria-invalid={showNameHint}
						aria-describedby={showNameHint ? 'edit-collection-name-hint' : undefined}
						onblur={() => (editTouched = true)}
					/>
					{#if showNameHint}
						<p id="edit-collection-name-hint" class="text-sm text-destructive">{nameHint}</p>
					{/if}
				</div>
				<SlugField
					id="edit-collection-slug"
					noun="collection"
					bind:value={editSlug}
					error={slugError}
					{regenerating}
					disabled={saving}
					{nameUnsaved}
					onRegenerate={regenerateSlug}
				/>
				<div class="space-y-1.5">
					<Label for="edit-collection-description">Description</Label>
					<Textarea
						id="edit-collection-description"
						bind:value={editDescription}
						placeholder="Optional"
					/>
				</div>
				{#if saveError}
					<p role="alert" class="text-sm text-destructive">{saveError}</p>
				{/if}
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => handleEditOpenChange(false)}>
					Cancel
				</Button>
				<Button type="submit" disabled={saving}>
					{saving ? 'Saving…' : 'Save'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

{#if !smart}
	<AddItemsDialog
		open={addOpen}
		collectionId={canonicalId}
		{itemTypes}
		onOpenChange={handleAddOpenChange}
		onAdded={refreshAfterChange}
	/>
{/if}

{#if linkedQuery}
	<SaveSmartCollectionDialog
		bind:open={linkedOpen}
		query={linkedQuery}
		title="Save as new, linked to this collection"
		intro="The new collection is always the items in this collection that match these conditions."
		onsaved={savedAsNew}
	/>
{/if}

{#if smart && !unreadable}
	<QueryBuilder
		bind:open={conditionsOpen}
		query={builderQuery}
		{catalogue}
		collections={allCollections}
		{collectionsFailed}
		onretrycollections={() => void loadCollections()}
		excludeCollectionId={canonicalId}
		{connections}
		warned={savedMarks.conditions}
		warnedMessages={savedMarks.messages}
		{sortWarned}
		error={conditionsError}
		title="Edit conditions"
		description={EDIT_CONDITIONS_DESCRIPTION}
		saving={conditionsSaving}
		onsave={() => void saveConditions()}
		oncancel={() => (conditionsOpen = false)}
		onchange={(next) => (draft = next)}
	/>
	<QueryBuilder
		bind:open={filtersOpen}
		query={adhoc}
		{catalogue}
		collections={allCollections}
		{collectionsFailed}
		onretrycollections={() => void loadCollections()}
		excludeCollectionId={canonicalId}
		{connections}
		warned={adhocMarks.conditions}
		warnedMessages={adhocMarks.messages}
		sortWarned={adhocMarks.sort}
		error={adhocError}
		notice={tooLarge ? NARROW_TOO_LARGE_MESSAGE : null}
		focus={filtersFocus}
		description="Narrow this collection further. Changes apply as you go and are not saved to the collection."
		onchange={(next, { debounce }) => writer.write(next, { debounce })}
	/>
	<SaveSmartCollectionDialog bind:open={saveOpen} query={combinedQuery} onsaved={savedAsNew} />
	<ConfirmDialog
		open={updateOpen}
		title="Update this collection?"
		description={updateDescription}
		busy={updating}
		busyLabel="Updating…"
		confirmLabel="Update collection"
		destructive={false}
		onOpenChange={handleUpdateOpenChange}
		onConfirm={confirmUpdate}
	/>
{/if}

{#snippet updateDescription()}
	{updateConfirmation(
		storedQuery ? countConditions(storedQuery) : 0,
		countConditions(combinedQuery),
		adhoc.sort.length > 0
	)}
	{#if updateError}
		<span role="alert" class="mt-2 block text-destructive">{updateError}</span>
	{/if}
{/snippet}

<CollectionExportDialog
	open={exportOptions !== null}
	options={exportOptions}
	busy={exporting}
	onChoose={exportAs}
	onOpenChange={(open) => !open && (exportOptions = null)}
/>
<ExportFlow bind:request={exportRequest} bind:busy={exporting} />

<ConfirmDialog
	open={confirmDelete}
	title="Delete this collection?"
	description="The items on it are kept."
	busy={deleting}
	busyLabel="Deleting…"
	confirmLabel="Delete"
	onOpenChange={handleDeleteOpenChange}
	onConfirm={handleDelete}
/>

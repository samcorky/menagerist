<script lang="ts">
	import { tick, untrack } from 'svelte';
	import UserAvatar from '$lib/components/user-avatar.svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { toast } from 'svelte-sonner';
	import { auth } from '$lib/auth.svelte.js';
	import { captureController } from '$lib/capture.svelte';
	import { shortcutsHelp } from '$lib/shortcuts-help.svelte';
	import { themeController } from '$lib/theme.svelte';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import {
		actionScore,
		matchActions,
		needsConfirmation,
		type PaletteAction
	} from '$lib/palette-actions';
	import { typeNames } from '$lib/type-names';
	import { ArrowRight, Clock, Search, Trash2, WandSparkles, X } from '@lucide/svelte';
	import * as InputGroup from '$lib/components/ui/input-group/index.js';
	import { viewKindLabel, viewPath } from '$lib/saved-views';
	import { collectionRouteParams } from '$lib/collections';
	import { type NodeTypeResponse } from '$lib/api/client';
	import { delayedLoading } from '$lib/delayed-loading.svelte';
	import { loadExampleIds } from '$lib/examples';
	import {
		loadItemTypes,
		searchEverything,
		type AsyncGroupKey,
		type GroupState,
		type Hit,
		type Results
	} from '$lib/palette-sources';
	import {
		descriptionSnippet,
		localScore,
		orderGroups,
		paletteLayout,
		roleLabel,
		savedFieldKind,
		preferencePath,
		settingPath,
		taskPath,
		EXAMPLE_PACKS_PAGE,
		SAVED_FIELDS_PAGE,
		USERS_PAGE,
		type PaletteGroup,
		type StaticRoute
	} from '$lib/palette-search';
	import { connectionMatch, matchContext } from '$lib/search-context';
	import { memory } from '$lib/memory.svelte';
	import {
		clearRecents,
		recentOpened,
		recentSearches,
		rememberOpened,
		rememberSearch,
		type RecentOpened
	} from '$lib/palette-recents';
	import { effectiveSchema } from '$lib/node-types';
	import {
		collectionsAtCap,
		defaultHighlight,
		firstLiveValue,
		liveMessage,
		paletteView,
		resultSubtitle,
		seeAllCollectionsPath,
		seeAllSearch
	} from '$lib/search-palette';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import { sourcesQuery } from '$lib/sources-view';
	import { searchPaletteController } from '$lib/search-palette.svelte';
	import * as Command from '$lib/components/ui/command/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { appearanceOf } from '$lib/type-inheritance';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';

	const DEBOUNCE_MS = 250;
	const SEE_ALL_VALUE = 'see-all-results';
	const SOURCES_VALUE = 'search-your-sources';
	const SEE_ALL_COLLECTIONS_VALUE = 'see-all-collections';
	const ASYNC_KEYS: AsyncGroupKey[] = [
		'items',
		'collections',
		'views',
		'itemTypes',
		'savedFields',
		'packs',
		'users',
		'preferences',
		'settings',
		'tasks',
		'collectionItems'
	];
	const GROUP_NOUN: Record<AsyncGroupKey, string> = {
		items: 'items',
		collections: 'collections',
		views: 'saved views',
		itemTypes: 'item types',
		savedFields: 'saved fields',
		packs: 'example packs',
		users: 'users',
		preferences: 'preferences',
		settings: 'settings',
		tasks: 'scheduled tasks',
		collectionItems: 'items in this collection'
	};

	const emptyResults = (): Results => ({
		items: { status: 'ok', rows: [] },
		collections: { status: 'ok', rows: [] },
		views: { status: 'ok', rows: [] },
		itemTypes: { status: 'ok', rows: [] },
		savedFields: { status: 'ok', rows: [] },
		packs: { status: 'ok', rows: [] },
		users: { status: 'ok', rows: [] },
		preferences: { status: 'ok', rows: [] },
		settings: { status: 'ok', rows: [] },
		tasks: { status: 'ok', rows: [] },
		collectionItems: { status: 'ok', rows: [] },
		pages: []
	});

	// `inline` hosts the search in the top bar (field plus a results dropdown) instead of a sheet.
	let { inline = false }: { inline?: boolean } = $props();

	let query = $state('');
	let groups = $state<Results>(emptyResults());
	// Sources still waiting on an answer for the current query
	let loading = $state<AsyncGroupKey[]>([]);
	// Sources being re-run from their retry row
	let retrying = $state<AsyncGroupKey[]>([]);
	let itemsAnswered = $state(false);
	let debouncing = $state(false);
	let highlighted = $state('');
	// The row the popup chose itself; an arrow key moves the highlight off it
	let autoHighlight = '';
	let types = $state<NodeTypeResponse[]>([]);
	let exampleIds = $state<ReadonlySet<string>>(new Set());
	let inputEl = $state<HTMLInputElement | null>(null);
	let host = $state<HTMLElement | null>(null);
	// Where focus was before the inline field took it, so Escape can give it back.
	let returnTo: HTMLElement | null = null;
	let seq = 0;
	// Set when the popup closes to navigate, so focus is left for the new page.
	let navigating = false;

	// §13a: the 300 ms starts when the request does, not at the keystroke
	const spinner = delayedLoading();

	// What the person is looking at decides which groups come first.
	const layout = $derived(paletteLayout(page.url.pathname));
	const canSettings = $derived(auth.can('settings:instance:read'));
	const canTasks = $derived(auth.can('scheduling:job:read'));
	const canUsers = $derived(auth.can('identity:user:list'));
	// Matched in the browser, as the pages are, and only the ones this person may run.
	const actionRows = $derived(matchActions(query, (permission) => auth.can(permission)));
	let confirmingSignOut = $state(false);
	// Only what this person may open is named, so nobody learns of a kind they cannot search.
	const hint = $derived.by(() => {
		const kinds = [
			'items',
			'collections',
			'item types',
			'saved fields',
			'saved views',
			'example packs',
			'pages',
			'preferences',
			...(canSettings ? ['settings'] : []),
			...(canTasks ? ['scheduled tasks'] : []),
			...(canUsers ? ['users'] : [])
		];
		return `Type to search ${kinds.slice(0, -1).join(', ')} and ${kinds[kinds.length - 1]}`;
	});

	const pending = $derived(debouncing || loading.length > 0);
	const okRows = <T,>(state: GroupState<T>): T[] => (state.status === 'ok' ? state.rows : []);
	// The server marks items of the collection being viewed, and they show in their own group.
	const otherItems = $derived(okRows(groups.items));
	const showSeeAllCollections = $derived(collectionsAtCap(okRows(groups.collections).length));
	const failedKeys = $derived(
		ASYNC_KEYS.filter((key) => groups[key].status === 'error' && !loading.includes(key))
	);
	const count = $derived(
		otherItems.length +
			okRows(groups.collectionItems).length +
			okRows(groups.collections).length +
			okRows(groups.itemTypes).length +
			okRows(groups.savedFields).length +
			okRows(groups.packs).length +
			okRows(groups.views).length +
			okRows(groups.users).length +
			okRows(groups.preferences).length +
			okRows(groups.settings).length +
			okRows(groups.tasks).length +
			groups.pages.length +
			actionRows.length
	);
	const paletteState = $derived({
		query,
		pending,
		showSpinner: spinner.show,
		count,
		failed: failedKeys.length
	});
	const view = $derived(paletteView(paletteState));
	const announcement = $derived(liveMessage(paletteState));
	// Rows from an earlier query stay up until their source answers; they cannot be opened
	const staleKeys = $derived<readonly PaletteGroup[]>(
		debouncing ? [...ASYNC_KEYS, 'pages'] : loading
	);
	// The best match in each group decides the order; the page only breaks ties.
	const displayOrder = $derived.by(() => {
		const best: Partial<Record<PaletteGroup, number>> = {};
		const score = (key: PaletteGroup, rows: Hit[]) => {
			if (rows.length > 0) best[key] = Math.max(...rows.map((r) => r.score));
		};
		score('items', otherItems);
		score('collections', okRows(groups.collections));
		score('itemTypes', okRows(groups.itemTypes));
		score('savedFields', okRows(groups.savedFields));
		score('packs', okRows(groups.packs));
		score('views', okRows(groups.views));
		score('users', okRows(groups.users));
		score('preferences', okRows(groups.preferences));
		score('settings', okRows(groups.settings));
		score('tasks', okRows(groups.tasks));
		score('collectionItems', okRows(groups.collectionItems));
		// Pages are matched in the browser, so it rates them on the server's scale.
		if (groups.pages.length > 0) {
			best.pages = Math.max(...groups.pages.map((r) => localScore(r.label, query)));
		}
		// An action ranks below a result that matches as well as it does, so a stray word never
		// puts a command first.
		if (actionRows.length > 0) {
			best.actions = Math.max(...actionRows.map((action) => actionScore(action, query)));
		}
		return orderGroups(layout.order, best);
	});
	// First row in display order that can be opened
	const firstValue = $derived(
		firstLiveValue(
			displayOrder.map((key) => ({
				values: rowValues(key),
				stale: staleKeys.includes(key)
			}))
		)
	);

	function rowValues(key: PaletteGroup): string[] {
		switch (key) {
			case 'items':
				return otherItems.map((r) => `item:${r.ref}`);
			case 'collectionItems':
				return okRows(groups.collectionItems).map((r) => `item:${r.ref}`);
			case 'collections':
				return [
					...okRows(groups.collections).map((r) => `collection:${r.ref}`),
					...(showSeeAllCollections ? [SEE_ALL_COLLECTIONS_VALUE] : [])
				];
			case 'itemTypes':
				return okRows(groups.itemTypes).map((r) => `type:${r.ref}`);
			case 'savedFields':
				return okRows(groups.savedFields).map((r) => `saved-field:${r.ref}`);
			case 'views':
				return okRows(groups.views).map((r) => `view:${r.ref}`);
			case 'packs':
				return okRows(groups.packs).map((r) => `pack:${r.ref}`);
			case 'users':
				return okRows(groups.users).map((r) => `user:${r.ref}`);
			case 'preferences':
				return okRows(groups.preferences).map((r) => `preference:${r.ref}`);
			case 'settings':
				return okRows(groups.settings).map((r) => `setting:${r.ref}`);
			case 'tasks':
				return okRows(groups.tasks).map((r) => `task:${r.ref}`);
			case 'pages':
				return groups.pages.map((r) => `page:${r.path}`);
			case 'actions':
				return actionRows.map((r) => `action:${r.id}`);
		}
	}

	function typeOf(item: Hit): NodeTypeResponse | undefined {
		return types.find((t) => t.slug === item.group);
	}

	function subtitle(item: Hit): string {
		const type = typeOf(item);
		const schema = effectiveSchema(type);
		const found = { name: item.title, description: item.description, attributes: item.attributes };
		return resultSubtitle(
			type ? typeNames(types).path(type.slug) : null,
			matchContext(found, schema, query) ?? connectionMatch(item)
		);
	}

	function countLabel(n: number): string {
		return n === 1 ? '1 item' : `${n} items`;
	}

	function settleHighlight() {
		if (highlighted !== '' && highlighted !== autoHighlight) return;
		highlighted = defaultHighlight(firstValue, itemsAnswered, SEE_ALL_VALUE);
		autoHighlight = highlighted;
	}

	const isStale = (key: PaletteGroup) => staleKeys.includes(key);
	const retryBusy = (key: AsyncGroupKey) => debouncing || loading.includes(key);
	// An errored group shows its retry row; one hidden while a new query reloads it does not
	const showFailed = (key: AsyncGroupKey) =>
		groups[key].status === 'error' && (!loading.includes(key) || retrying.includes(key));

	function retry(key: AsyncGroupKey) {
		if (retryBusy(key)) return;
		retrying = [...retrying, key];
		run(query.trim(), [key]);
	}

	function run(text: string, only?: AsyncGroupKey[]) {
		const mine = only ? seq : ++seq;
		debouncing = false;
		if (!only) itemsAnswered = false;
		loading = [...new Set([...loading, ...(only ?? ASYNC_KEYS)])];
		spinner.set(true);
		void searchEverything(
			text,
			(partial) => {
				groups = { ...groups, ...partial };
				const settled = Object.keys(partial) as (keyof Results)[];
				loading = loading.filter((key) => !settled.includes(key));
				if (settled.includes('items')) itemsAnswered = true;
				if (retrying.some((key) => settled.includes(key))) {
					retrying = retrying.filter((key) => !settled.includes(key));
					// The retry row may unmount under the focused button
					void tick().then(() => {
						if (!document.activeElement || document.activeElement === document.body) {
							inputEl?.focus();
						}
					});
				}
				if (loading.length === 0) spinner.set(false);
				settleHighlight();
			},
			() => mine === seq,
			only,
			{ layout }
		);
	}

	// Debounced search; a blank query cancels anything in flight.
	$effect(() => {
		const text = query.trim();
		if (!searchPaletteController.open) return;
		if (!text) {
			seq++;
			debouncing = false;
			loading = [];
			retrying = [];
			spinner.set(false);
			groups = emptyResults();
			highlighted = '';
			autoHighlight = '';
			return;
		}
		const timer = setTimeout(() => run(text), DEBOUNCE_MS);
		debouncing = true;
		retrying = [];
		highlighted = SEE_ALL_VALUE;
		autoHighlight = SEE_ALL_VALUE;
		return () => clearTimeout(timer);
	});

	// What this person searched for and opened here lately, shown while the field is empty. The
	// popup opening is a good moment to pick up what other devices added.
	const recents = $derived({ searches: recentSearches(), opened: recentOpened() });
	$effect(() => {
		if (searchPaletteController.open) void memory.sync();
	});

	$effect(() => {
		if (!searchPaletteController.open) return;
		void loadItemTypes()
			.then((loaded) => (types = loaded))
			.catch(() => {});
		void loadExampleIds().then((ids) => (exampleIds = ids.items));
		void enrichmentSources.load();
	});

	// A shortcut (or anything else) opening the inline search lands focus in its field.
	$effect(() => {
		if (!inline || !searchPaletteController.open || !inputEl) return;
		if (document.activeElement !== inputEl) {
			const active = document.activeElement;
			returnTo = active instanceof HTMLElement && active !== document.body ? active : null;
			inputEl.focus();
		}
	});

	// The field keeps focus after a result is opened, so focusing it again opens nothing: typing
	// into it has to bring the results back. Only a change to the text does: the results closing
	// on blur must not open them again while the text is kept.
	$effect(() => {
		if (inline && query.trim() !== '' && !untrack(() => searchPaletteController.open)) {
			searchPaletteController.show();
		}
	});

	function onInlineFocusIn() {
		if (!searchPaletteController.open) searchPaletteController.show();
	}

	// Judged a tick later: a row that unmounts under the focused button (a retry) drops focus to
	// the page for a moment before the palette puts it back in the field.
	let focusOutTimer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => () => clearTimeout(focusOutTimer));

	function onInlineFocusOut() {
		clearTimeout(focusOutTimer);
		focusOutTimer = setTimeout(() => {
			if (!host?.contains(document.activeElement)) closeKeepingText();
		}, 0);
	}

	// Leaving the field closes the results but keeps what was typed, so coming back finds it where
	// it was; Escape and choosing a result are what clear it.
	function closeKeepingText() {
		searchPaletteController.hide();
	}

	// Escape first clears what was typed, then closes and hands focus back.
	function onInlineKeydown(event: KeyboardEvent) {
		if (event.key !== 'Escape') return;
		event.preventDefault();
		event.stopPropagation();
		if (query !== '') {
			query = '';
			return;
		}
		const back = returnTo;
		returnTo = null;
		inputEl?.blur();
		onOpenChange(false);
		back?.focus();
	}

	function onOpenChange(open: boolean) {
		if (open) {
			searchPaletteController.show();
			return;
		}
		searchPaletteController.hide();
		seq++;
		query = '';
		groups = emptyResults();
		loading = [];
		retrying = [];
		highlighted = '';
		autoHighlight = '';
		debouncing = false;
		spinner.set(false);
	}

	function choose(key: PaletteGroup, go: () => void) {
		if (isStale(key)) return seeAll();
		rememberSearch(query);
		navigating = true;
		onOpenChange(false);
		go();
	}

	const gotoItem = (ref: string) => void goto(resolve('/items/[id]', { id: ref }));
	const gotoCollection = (ref: string, slug: string) =>
		void goto(resolve('/collections/[id]', collectionRouteParams({ id: ref, slug })));
	const openItem = (item: Hit, key: PaletteGroup = 'items') =>
		choose(key, () => {
			rememberOpened({
				kind: 'item',
				ref: item.ref,
				title: item.title,
				type: item.group ?? undefined
			});
			gotoItem(item.ref);
		});
	const openCollection = (collection: Hit) =>
		choose('collections', () => {
			const slug = collection.slug ?? collection.ref;
			rememberOpened({
				kind: 'collection',
				ref: collection.ref,
				title: collection.title,
				slug
			});
			gotoCollection(collection.ref, slug);
		});

	// A recent search fills the field and searches again; a recent result opens as it did.
	function searchAgain(text: string) {
		query = text;
		inputEl?.focus();
	}
	function openRecent(row: RecentOpened) {
		rememberOpened(row);
		navigating = true;
		onOpenChange(false);
		if (row.kind === 'item') gotoItem(row.ref);
		else gotoCollection(row.ref, row.slug ?? row.ref);
	}
	function forgetRecents() {
		clearRecents();
		inputEl?.focus();
	}
	const hasRecents = $derived(recents.searches.length > 0 || recents.opened.length > 0);
	// Built before choose() closes the popup, which clears the query
	const openAllCollections = () => {
		const path = seeAllCollectionsPath(query);
		choose('collections', () => void goto(resolve(path)));
	};
	const openItemType = (slug: string) =>
		choose(
			'itemTypes',
			() => void goto(resolve(`/items?${new URLSearchParams({ type: slug }).toString()}`))
		);
	// `resolve` has one overload per route, and TypeScript cannot check a union of more than 25
	// routes against them, so a static route is given as the one it accepts for any of them.
	const href = (path: StaticRoute) => resolve(path as '/');
	/** Runs an action. It leaves the popup first; one that asks, asks in a dialog of its own. */
	function runAction(action: PaletteAction) {
		onOpenChange(false);
		switch (action.id) {
			case 'add-item':
				captureController.show();
				break;
			case 'add-collection':
				navigating = true;
				void goto(resolve('/collections?new=1'));
				break;
			case 'theme-light':
				themeController.set('light');
				break;
			case 'theme-dark':
				themeController.set('dark');
				break;
			case 'theme-system':
				themeController.set('system');
				break;
			case 'shortcuts':
				shortcutsHelp.show();
				break;
			case 'sign-out':
				confirmingSignOut = needsConfirmation(action.id);
				break;
		}
	}

	async function signOut() {
		confirmingSignOut = false;
		const result = await auth.signOut();
		if (!result.ok) toast.error("Couldn't sign out", { description: result.message });
	}

	const openPage = (path: StaticRoute) => choose('pages', () => void goto(href(path)));
	// The pages open at the top: none of them takes a link to one row.
	const openSavedField = () => choose('savedFields', () => void goto(href(SAVED_FIELDS_PAGE)));
	const openView = (view: Hit) =>
		choose('views', () => void goto(resolve(viewPath(view.slug ?? view.ref))));
	const openPack = () => choose('packs', () => void goto(href(EXAMPLE_PACKS_PAGE)));
	const openUser = () => choose('users', () => void goto(href(USERS_PAGE)));
	const openPreference = (preference: Hit) =>
		choose(
			'preferences',
			() =>
				void goto(resolve(preferencePath({ key: preference.ref, group: preference.group ?? '' })))
		);
	const openSetting = (setting: Hit) =>
		choose(
			'settings',
			() => void goto(resolve(settingPath({ key: setting.ref, group: setting.group ?? '' })))
		);
	const openTask = (task: Hit) =>
		choose('tasks', () => void goto(resolve(taskPath({ job_key: task.ref }))));

	function seeAll() {
		const search = seeAllSearch(query);
		rememberSearch(query);
		navigating = true;
		onOpenChange(false);
		void goto(resolve(`/items?${search}`));
	}

	// The sources are searched on their own page, never from here: the popup stays with a person's
	// own things.
	function searchSources() {
		const words = query.trim();
		navigating = true;
		onOpenChange(false);
		const path = resolve('/sources');
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- `path` is resolved; only the query is added
		void goto(`${path}${sourcesQuery(words)}`);
	}
</script>

{#snippet failedRow(key: AsyncGroupKey)}
	<div class="flex items-center justify-between gap-2 px-2 text-sm pointer-coarse:min-h-11">
		<span class="text-muted-foreground">Couldn't search {GROUP_NOUN[key]}</span>
		<!-- aria-disabled, not disabled, so focus stays on the button while it reloads -->
		<Button
			variant="outline"
			class={['pointer-coarse:min-h-11', retryBusy(key) && 'opacity-50']}
			aria-label={`Try searching ${GROUP_NOUN[key]} again`}
			aria-disabled={retryBusy(key)}
			onclick={() => retry(key)}
			onkeydown={(e) => {
				// Command.Root would otherwise treat Enter as selecting the highlighted row
				if (e.key === 'Enter') e.stopPropagation();
			}}
		>
			{retrying.includes(key) ? 'Retrying…' : 'Try again'}
		</Button>
	</div>
{/snippet}

{#snippet itemGroup(key: 'items' | 'collectionItems', heading: string, rows: Hit[])}
	{#if showFailed(key)}
		<Command.Group {heading}>{@render failedRow(key)}</Command.Group>
	{:else if rows.length > 0}
		<Command.Group {heading}>
			{#each rows as item (item.ref)}
				{const sub = $derived(subtitle(item))}
				{const look = $derived(appearanceOf(item.group, types))}
				<Command.Item
					disabled={isStale(key)}
					value={`item:${item.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openItem(item, key)}
				>
					<!-- The type's icon in its colour; the subtitle names it. -->
					<TypeIcon icon={look.icon} colour={look.colour} class="self-start pt-0.5 text-base" />
					<div class="min-w-0 flex-1">
						<div class="flex items-center gap-2">
							<!-- Two lines on a phone, where one cuts most names short -->
							<span class="font-medium break-words max-sm:line-clamp-2 sm:truncate">
								{item.title}
							</span>
							{#if exampleIds.has(item.ref)}
								<Badge variant="outline" class="shrink-0 text-muted-foreground">Example</Badge>
							{/if}
						</div>
						{#if sub}
							<p class="truncate text-xs text-muted-foreground">{sub}</p>
						{/if}
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet collectionsGroup()}
	{#if showFailed('collections')}
		<Command.Group heading="Collections">{@render failedRow('collections')}</Command.Group>
	{:else if okRows(groups.collections).length > 0}
		<Command.Group heading="Collections">
			{#each okRows(groups.collections) as collection (collection.ref)}
				<Command.Item
					disabled={isStale('collections')}
					value={`collection:${collection.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openCollection(collection)}
				>
					<div class="min-w-0 flex-1">
						<span class="block font-medium break-words max-sm:line-clamp-2 sm:truncate">
							{collection.title}
						</span>
						<p class="truncate text-xs text-muted-foreground">
							{countLabel(collection.item_count ?? 0)}
						</p>
					</div>
				</Command.Item>
			{/each}
			{#if showSeeAllCollections}
				<Command.Item
					disabled={isStale('collections')}
					value={SEE_ALL_COLLECTIONS_VALUE}
					class="pointer-coarse:min-h-11"
					onSelect={openAllCollections}
				>
					<Search class="size-4" />
					<span class="flex-1">See all collections</span>
					<ArrowRight class="size-4" />
				</Command.Item>
			{/if}
		</Command.Group>
	{/if}
{/snippet}

{#snippet itemTypesGroup()}
	{#if showFailed('itemTypes')}
		<Command.Group heading="Item types">{@render failedRow('itemTypes')}</Command.Group>
	{:else if okRows(groups.itemTypes).length > 0}
		<Command.Group heading="Item types">
			{#each okRows(groups.itemTypes) as type (type.ref)}
				<Command.Item
					disabled={isStale('itemTypes')}
					value={`type:${type.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openItemType(type.ref)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{type.title}</span>
						<p class="truncate text-xs text-muted-foreground">Item type</p>
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet savedFieldsGroup()}
	{#if showFailed('savedFields')}
		<Command.Group heading="Saved fields">{@render failedRow('savedFields')}</Command.Group>
	{:else if okRows(groups.savedFields).length > 0}
		<Command.Group heading="Saved fields">
			{#each okRows(groups.savedFields) as field (field.ref)}
				<Command.Item
					disabled={isStale('savedFields')}
					value={`saved-field:${field.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={openSavedField}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{field.title}</span>
						<p class="truncate text-xs text-muted-foreground">{savedFieldKind(field.group)}</p>
						{#if descriptionSnippet(field.title, field.description, query)}
							<p class="truncate text-xs text-muted-foreground">
								{descriptionSnippet(field.title, field.description, query)}
							</p>
						{/if}
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet viewsGroup()}
	{#if showFailed('views')}
		<Command.Group heading="Saved views">{@render failedRow('views')}</Command.Group>
	{:else if okRows(groups.views).length > 0}
		<Command.Group heading="Saved views">
			{#each okRows(groups.views) as view (view.ref)}
				<Command.Item
					disabled={isStale('views')}
					value={`view:${view.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openView(view)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{view.title}</span>
						<p class="truncate text-xs text-muted-foreground">{viewKindLabel(view.group)}</p>
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet packsGroup()}
	{#if showFailed('packs')}
		<Command.Group heading="Example packs">{@render failedRow('packs')}</Command.Group>
	{:else if okRows(groups.packs).length > 0}
		<Command.Group heading="Example packs">
			{#each okRows(groups.packs) as pack (pack.ref)}
				<Command.Item
					disabled={isStale('packs')}
					value={`pack:${pack.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={openPack}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{pack.title}</span>
						<p class="truncate text-xs text-muted-foreground">Example pack</p>
						{#if descriptionSnippet(pack.title, pack.description, query)}
							<p class="truncate text-xs text-muted-foreground">
								{descriptionSnippet(pack.title, pack.description, query)}
							</p>
						{/if}
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet usersGroup()}
	{#if showFailed('users')}
		<Command.Group heading="Users">{@render failedRow('users')}</Command.Group>
	{:else if okRows(groups.users).length > 0}
		<Command.Group heading="Users">
			{#each okRows(groups.users) as person (person.ref)}
				<Command.Item
					disabled={isStale('users')}
					value={`user:${person.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={openUser}
				>
					<UserAvatar
						userId={person.ref}
						displayName={person.title}
						avatarVersion={person.avatar_version}
						size="md"
						decorative
					/>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{person.title}</span>
						<p class="truncate text-xs text-muted-foreground">
							{person.description} · {roleLabel(person.group)}
						</p>
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet preferencesGroup()}
	{#if showFailed('preferences')}
		<Command.Group heading="Preferences">{@render failedRow('preferences')}</Command.Group>
	{:else if okRows(groups.preferences).length > 0}
		<Command.Group heading="Preferences">
			{#each okRows(groups.preferences) as preference (preference.ref)}
				<Command.Item
					disabled={isStale('preferences')}
					value={`preference:${preference.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openPreference(preference)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{preference.title}</span>
						<p class="truncate text-xs text-muted-foreground">
							Preference · {preference.group_title ?? preference.group}
						</p>
						{#if descriptionSnippet(preference.title, preference.description, query)}
							<p class="truncate text-xs text-muted-foreground">
								{descriptionSnippet(preference.title, preference.description, query)}
							</p>
						{/if}
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet settingsGroup()}
	{#if showFailed('settings')}
		<Command.Group heading="Settings">{@render failedRow('settings')}</Command.Group>
	{:else if okRows(groups.settings).length > 0}
		<Command.Group heading="Settings">
			{#each okRows(groups.settings) as setting (setting.ref)}
				<Command.Item
					disabled={isStale('settings')}
					value={`setting:${setting.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openSetting(setting)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{setting.title}</span>
						<p class="truncate text-xs text-muted-foreground">
							Setting · {setting.group_title ?? setting.group}
						</p>
						{#if descriptionSnippet(setting.title, setting.description, query)}
							<p class="truncate text-xs text-muted-foreground">
								{descriptionSnippet(setting.title, setting.description, query)}
							</p>
						{/if}
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet tasksGroup()}
	{#if showFailed('tasks')}
		<Command.Group heading="Scheduled tasks">{@render failedRow('tasks')}</Command.Group>
	{:else if okRows(groups.tasks).length > 0}
		<Command.Group heading="Scheduled tasks">
			{#each okRows(groups.tasks) as task (task.ref)}
				<Command.Item
					disabled={isStale('tasks')}
					value={`task:${task.ref}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openTask(task)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{task.title}</span>
						<p class="truncate text-xs text-muted-foreground">Scheduled task</p>
						{#if descriptionSnippet(task.title, task.description, query)}
							<p class="truncate text-xs text-muted-foreground">
								{descriptionSnippet(task.title, task.description, query)}
							</p>
						{/if}
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet pagesGroup()}
	{#if groups.pages.length > 0}
		<Command.Group heading="Pages">
			{#each groups.pages as page (page.path)}
				<Command.Item
					disabled={isStale('pages')}
					value={`page:${page.path}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => openPage(page.path)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{page.label}</span>
						<p class="truncate text-xs text-muted-foreground">Page</p>
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet actionsGroup()}
	{#if actionRows.length > 0}
		<Command.Group heading="Actions">
			{#each actionRows as action (action.id)}
				<Command.Item
					value={`action:${action.id}`}
					class="pointer-coarse:min-h-11"
					onSelect={() => runAction(action)}
				>
					<div class="min-w-0 flex-1">
						<span class="block truncate font-medium">{action.label}</span>
						<p class="truncate text-xs text-muted-foreground">Action</p>
					</div>
				</Command.Item>
			{/each}
		</Command.Group>
	{/if}
{/snippet}

{#snippet results()}
	{#if view === 'hint'}
		<p class="py-6 text-center text-sm text-muted-foreground" aria-hidden="true">
			{hint}
		</p>
	{:else if view === 'loading'}
		<div class="flex justify-center py-6" aria-hidden="true">
			<Spinner class="size-5" />
		</div>
	{:else if view === 'empty'}
		<p class="py-6 text-center text-sm text-muted-foreground" aria-hidden="true">
			Nothing found for "{query.trim()}"
		</p>
	{/if}
	{#if view === 'hint' && hasRecents}
		<Command.List class={inline ? 'max-h-[60dvh]' : 'mt-2 max-h-[50dvh]'}>
			{#if recents.searches.length > 0}
				<Command.Group heading="Recent searches">
					{#each recents.searches as text (text)}
						<Command.Item
							value={`recent-search:${text}`}
							class="pointer-coarse:min-h-11"
							onSelect={() => searchAgain(text)}
						>
							<Clock class="size-4" />
							<span class="min-w-0 flex-1 truncate">{text}</span>
						</Command.Item>
					{/each}
				</Command.Group>
			{/if}
			{#if recents.opened.length > 0}
				<Command.Group heading="Recently opened">
					{#each recents.opened as row (row.kind + row.ref)}
						{const look = $derived(appearanceOf(row.type ?? '', types))}
						<Command.Item
							value={`recent-open:${row.kind}:${row.ref}`}
							class="pointer-coarse:min-h-11"
							onSelect={() => openRecent(row)}
						>
							{#if row.kind === 'item'}
								<TypeIcon icon={look.icon} colour={look.colour} class="text-base" />
							{/if}
							<div class="min-w-0 flex-1">
								<span class="block font-medium break-words max-sm:line-clamp-2 sm:truncate">
									{row.title}
								</span>
								<p class="truncate text-xs text-muted-foreground">
									{row.kind === 'item' ? 'Item' : 'Collection'}
								</p>
							</div>
						</Command.Item>
					{/each}
				</Command.Group>
			{/if}
			<Command.Item value="recents-clear" class="pointer-coarse:min-h-11" onSelect={forgetRecents}>
				<Trash2 class="size-4" />
				<span class="flex-1">Clear recent searches and results</span>
			</Command.Item>
		</Command.List>
	{/if}
	{#if view !== 'hint'}
		<Command.List class={inline ? 'max-h-[60dvh]' : 'mt-2 max-h-[50dvh]'}>
			{#each displayOrder as key (key)}
				{#if key === 'items'}
					{@render itemGroup('items', 'Items', otherItems)}
				{:else if key === 'collectionItems'}
					{@render itemGroup(
						'collectionItems',
						'In this collection',
						okRows(groups.collectionItems)
					)}
				{:else if key === 'collections'}
					{@render collectionsGroup()}
				{:else if key === 'itemTypes'}
					{@render itemTypesGroup()}
				{:else if key === 'savedFields'}
					{@render savedFieldsGroup()}
				{:else if key === 'views'}
					{@render viewsGroup()}
				{:else if key === 'packs'}
					{@render packsGroup()}
				{:else if key === 'users'}
					{@render usersGroup()}
				{:else if key === 'preferences'}
					{@render preferencesGroup()}
				{:else if key === 'settings'}
					{@render settingsGroup()}
				{:else if key === 'tasks'}
					{@render tasksGroup()}
				{:else if key === 'pages'}
					{@render pagesGroup()}
				{:else}
					{@render actionsGroup()}
				{/if}
			{/each}
			{#if enrichmentSources.on}
				<Command.Item
					value={SOURCES_VALUE}
					class="pointer-coarse:min-h-11"
					onSelect={searchSources}
				>
					<WandSparkles class="size-4" />
					<span class="line-clamp-2 min-w-0 flex-1 break-words">
						Search your sources for “{query.trim()}”
					</span>
					<ArrowRight class="size-4" />
				</Command.Item>
			{/if}
			<Command.Item value={SEE_ALL_VALUE} class="pointer-coarse:min-h-11" onSelect={seeAll}>
				<Search class="size-4" />
				<span class="flex-1">See all results in Items</span>
				<ArrowRight class="size-4" />
			</Command.Item>
		</Command.List>
	{/if}
{/snippet}

{#snippet panel()}
	<Command.Root
		shouldFilter={false}
		loop
		bind:value={highlighted}
		class={inline ? 'overflow-visible rounded-none bg-transparent p-0' : 'mt-3 bg-transparent p-0'}
	>
		<Command.Input
			bind:ref={inputEl}
			bind:value={query}
			placeholder="Search everything…"
			aria-label="Search"
			wrapperClass={inline ? 'p-0' : undefined}
			class="pointer-coarse:h-11"
		>
			{#snippet end()}
				{#if query !== ''}
					<!-- mousedown would take focus from the field; clearing leaves the person typing there -->
					<InputGroup.Button
						size="icon-xs"
						aria-label="Clear search"
						class="pointer-coarse:size-9"
						onmousedown={(event: MouseEvent) => event.preventDefault()}
						onclick={() => {
							query = '';
							inputEl?.focus();
						}}
					>
						<X class="size-4" />
					</InputGroup.Button>
				{/if}
			{/snippet}
		</Command.Input>
		<p class="sr-only" role="status" aria-live="polite">{announcement}</p>
		{#if inline}
			{#if searchPaletteController.open}
				<!-- mousedown would blur the field and close the results before a click lands -->
				<div
					class="absolute inset-x-0 top-full z-50 mt-1 max-h-[70dvh] overflow-y-auto rounded-2xl border bg-popover p-1 text-popover-foreground shadow-lg"
					onmousedown={(event) => event.preventDefault()}
					role="presentation"
				>
					{@render results()}
				</div>
			{/if}
		{:else}
			{@render results()}
		{/if}
	</Command.Root>
{/snippet}

{#if inline}
	<!-- The listeners only watch focus and Escape bubbling up from the field inside. -->
	<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
	<div
		bind:this={host}
		role="search"
		aria-label="Search"
		data-search-inline
		data-state={searchPaletteController.open ? 'open' : 'closed'}
		class="relative w-full"
		onfocusin={onInlineFocusIn}
		onfocusout={onInlineFocusOut}
		onkeydown={onInlineKeydown}
	>
		{@render panel()}
	</div>
{:else}
	<ResponsiveDialog.Root open={searchPaletteController.open} {onOpenChange}>
		<ResponsiveDialog.Content
			title="Search"
			size="lg"
			onOpenAutoFocus={(e) => {
				e.preventDefault();
				inputEl?.focus();
			}}
			onCloseAutoFocus={(e) => {
				if (!navigating) return;
				navigating = false;
				e.preventDefault();
			}}
		>
			{@render panel()}
		</ResponsiveDialog.Content>
	</ResponsiveDialog.Root>
{/if}

<ConfirmDialog
	open={confirmingSignOut}
	title="Sign out?"
	description="You will need to sign in again to use Menagerist."
	confirmLabel="Sign out"
	destructive={false}
	onOpenChange={(open) => (confirmingSignOut = open)}
	onConfirm={() => void signOut()}
/>

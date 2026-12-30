<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import { resolve } from '$app/paths';
	import { Download, MoreVertical, Tag, Pencil, Plus, Trash2 } from '@lucide/svelte';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js';
	import { wide } from '$lib/viewport.svelte';
	import ListRowSkeleton from '$lib/components/list-row-skeleton.svelte';
	import ListFoot from '$lib/components/list-foot.svelte';
	import { PagedList } from '$lib/paged-list.svelte';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		countNodeTypes,
		listNodes,
		listNodeTypes,
		createNodeType,
		updateNodeType,
		deleteNodeType,
		restoreNodeType,
		planParentChange,
		listEnrichmentProviders,
		listTypeSources,
		setTypeSources,
		type EnrichmentProviderResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import ExportFlow from '$lib/components/export-flow.svelte';
	import type { ExportRequest } from '$lib/preset-packs';
	import { slugify } from '$lib/utils.js';
	import { loadExampleIds } from '$lib/examples';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { Textarea } from '$lib/components/ui/textarea/index.js';
	import { auth } from '$lib/auth.svelte.js';
	import BackButton from '$lib/components/back-button.svelte';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { offlineController } from '$lib/offline.svelte.js';
	import IconButton from '$lib/components/icon-button.svelte';
	import TypeAppearanceFields from '$lib/components/type-appearance-fields.svelte';
	import TypeEditorDialog from '$lib/components/type-editor-dialog.svelte';
	import TypeHistory from '$lib/components/type-history.svelte';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import SchemaEditor from '$lib/components/schema-editor.svelte';
	import ItemTypeExtraDetails from '$lib/components/item-type-extra-details.svelte';
	import SubtypeSharedFields from '$lib/components/subtype-shared-fields.svelte';
	import { readSchemaMeta, withSchemaMeta } from '$lib/schema-meta';
	import ParentTypeField from '$lib/components/parent-type-field.svelte';
	import EnrichFromSection from '$lib/components/enrich-from-section.svelte';
	import { mappingTargets } from '$lib/saved-mappings';
	import {
		liveFieldKeys,
		rowsFromSources,
		sourcesChanged,
		sourcesRequest,
		type SourceRow
	} from '$lib/enrich-from';
	import ParentChangeDialog from '$lib/components/parent-change-dialog.svelte';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { parentChangeQuestion, type ParentChangeQuestion } from '$lib/parent-change';
	import { appearanceOf, settingsOf, type TypeSettings } from '$lib/type-inheritance';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';
	import { inFamilyOrder, withFamilies } from '$lib/type-names';
	import type { AttributesSchema } from '$lib/schema-types';
	import { settleSchema } from '$lib/schema-editor-items';

	const PAGE_SIZE = 50;

	// The server matches, and the list pages through the matches.
	const list = new PagedList<NodeTypeResponse, { q: string }>(({ after, params }) =>
		listNodeTypes({ query: { after, limit: PAGE_SIZE, q: params.q || undefined } })
	);
	const categories = $derived(list.rows);
	const loading = $derived(list.loading);
	const hasMore = $derived(list.hasMore);
	const loadFailed = $derived(list.failed);
	// A later page that would not load: the list says so and offers Try again (#588).
	const pageFailed = $derived(list.nextFailed);
	let exampleTypeIds = $state<ReadonlySet<string>>(new Set());
	// Items per type slug; null until counted, so a failed count shows no number rather than a wrong one.
	let itemCounts = $state<ReadonlyMap<string, number> | null>(null);

	// A type that has made no choice of its own about how it looks and behaves.
	const NO_SETTINGS: NodeTypeResponse['settings'] = {
		source_picture: null,
		connections_first: null,
		card_fit: null,
		card_style: null,
		enrich_pictures: null,
		sources_panel: null
	};

	// One editor serves both creating (editingId null) and editing.
	let editorOpen = $state(false);
	let editingId = $state<string | null>(null);
	let label = $state('');
	let description = $state('');
	let schema = $state<AttributesSchema | null>(null);
	let settings = $state<NodeTypeResponse['settings']>({ ...NO_SETTINGS });
	let icon = $state<string | null>(null);
	let colour = $state<string | null>(null);
	// The slug of the type this one is a subtype of; `savedParent` is what it was when opened.
	let parent = $state<string | null>(null);
	let savedParent = $state<string | null>(null);
	let saving = $state(false);
	// The outside sources this type is enriched from, chosen while one is created or edited (a new
	// type is given its sources once it exists). `savedSources` is what they were when the editor
	// opened; `sourceNames` names the ones that are now turned off.
	let sourceRows = $state<SourceRow[]>([]);
	let savedSources = $state<SourceRow[]>([]);
	let sourceNames = $state<Record<string, string>>({});
	let providers = $state<EnrichmentProviderResponse[]>([]);
	// Every type, for the "Subtype of" choices: the list above is paged.
	let allTypes = $state<NodeTypeResponse[]>([]);
	let allLoaded = $state(false);
	// A change of parent that needs an answer before it is saved.
	let parentAsk = $state<Exclude<
		ParentChangeQuestion,
		{ kind: 'none' } | { kind: 'blocked' }
	> | null>(null);
	let query = $state('');
	let appliedQ = $state('');

	let confirmTarget = $state<NodeTypeResponse | null>(null);
	let deletingId = $state<string | null>(null);
	let exportRequest = $state<ExportRequest | null>(null);
	let exporting = $state(false);
	const exportBusy = $derived(exporting || exportRequest !== null);
	// Whether the export under way is of the selection, which is cleared once it is saved.
	let exportingSelection = false;
	const selectedIds = new SvelteSet<string>();
	// Read from the list so a type that has gone leaves the selection.
	const selected = $derived(categories.filter((c) => selectedIds.has(c.id)));

	/** Save the types, with the lists they use, as one file someone else can import. */
	function exportTypes(types: NodeTypeResponse[], name: string) {
		if (exportBusy) return;
		exportRequest = { body: { item_type_ids: types.map((t) => t.id) }, name };
	}

	function handleExport(cat: NodeTypeResponse) {
		exportingSelection = false;
		exportTypes([cat], cat.label);
	}

	function setSelected(id: string, on: boolean) {
		if (on) selectedIds.add(id);
		else selectedIds.delete(id);
	}

	function exportSelected() {
		if (selected.length === 0) return;
		exportingSelection = true;
		exportTypes(selected, 'Item types');
	}

	function openCreate() {
		editingId = null;
		label = '';
		description = '';
		schema = null;
		settings = { ...NO_SETTINGS };
		icon = null;
		colour = null;
		parent = null;
		savedParent = null;
		sourceRows = [];
		savedSources = [];
		sourceNames = {};
		editorOpen = true;
		void loadProviders();
	}

	const editingType = $derived(categories.find((c) => c.id === editingId) ?? null);
	// The schema editor reads its schema once; a new value here remounts it.
	let schemaRevision = $state(0);

	// Families are read from the complete set, so it follows every change to a row.
	function setType(updated: NodeTypeResponse) {
		list.rows = categories.map((c) => (c.id === updated.id ? updated : c));
		allTypes = allTypes.map((c) => (c.id === updated.id ? updated : c));
	}

	function dropType(id: string) {
		list.rows = categories.filter((c) => c.id !== id);
		allTypes = allTypes.filter((c) => c.id !== id);
	}

	function restoreType(type: NodeTypeResponse) {
		list.rows = [type, ...categories];
		allTypes = [type, ...allTypes.filter((c) => c.id !== type.id)];
	}

	// A promoted field is saved already: add it to the open, unsaved schema too, so Save keeps it.
	function handlePromoted(updated: NodeTypeResponse, key: string) {
		setType(updated);
		const property = (updated.attributes_schema as AttributesSchema | null)?.properties?.[key];
		if (!property) return;
		const current = schema ?? (updated.attributes_schema as AttributesSchema);
		schema = { ...current, properties: { ...current.properties, [key]: property } };
		schemaRevision += 1;
	}

	// A field moved up from the subtypes is saved already, and may now be required of the parent:
	// the open schema gets both, so Save keeps them, and the subtypes are read again as they lost it.
	async function handleSubtypeFieldPromoted(updated: NodeTypeResponse, key: string) {
		handlePromoted(updated, key);
		if (schema && readSchemaMeta(updated.attributes_schema).required?.includes(key)) {
			const required = readSchemaMeta(schema).required ?? [];
			if (!required.includes(key))
				schema = withSchemaMeta(schema, { required: [...required, key] });
			schemaRevision += 1;
		}
		await refreshTypes();
	}

	function openEdit(cat: NodeTypeResponse) {
		editingId = cat.id;
		label = cat.label;
		description = cat.description ?? '';
		// As the schema editor will write it, so opening the editor is not a change.
		schema = settleSchema((cat.attributes_schema as AttributesSchema | null) ?? null);
		settings = { ...NO_SETTINGS, ...cat.settings };
		icon = cat.icon ?? null;
		colour = cat.colour ?? null;
		parent = cat.parent ?? null;
		savedParent = cat.parent ?? null;
		sourceRows = [];
		savedSources = [];
		editorOpen = true;
		void loadSources(cat.id);
	}

	/** The sources an administrator has turned on; a failure just hides the section. */
	async function loadProviders() {
		providers = (await listEnrichmentProviders()).data ?? [];
	}

	/** Read the sources that are on and the ones this type uses; a failure just hides the section. */
	async function loadSources(typeId: string) {
		const [on, own] = await Promise.all([
			listEnrichmentProviders(),
			listTypeSources({ path: { node_type_id: typeId } })
		]);
		// The editor may have moved on to another type while these were loading.
		if (editingId !== typeId) return;
		providers = on.data ?? [];
		const loaded = own.data ?? [];
		sourceNames = Object.fromEntries(loaded.map((s) => [s.provider, s.provider_label]));
		savedSources = rowsFromSources(loaded);
		sourceRows = rowsFromSources(loaded);
	}

	// The type's own choices about how it looks and behaves (#1228, #1079, #1214); an empty one is
	// left to its parent and then to the default. A choice is kept only where it differs from what
	// the type would do anyway, so one that agrees with its parent goes on following it.
	const inheritedSettings = $derived(settingsOf(parent, allTypes));
	const chosen = $derived({
		source_picture: settings.source_picture ?? inheritedSettings.source_picture,
		connections_first: settings.connections_first ?? inheritedSettings.connections_first,
		card_fit: settings.card_fit ?? inheritedSettings.card_fit,
		card_style: settings.card_style ?? inheritedSettings.card_style,
		enrich_pictures: settings.enrich_pictures ?? inheritedSettings.enrich_pictures,
		sources_panel: settings.sources_panel ?? inheritedSettings.sources_panel
	});
	function choose<K extends keyof TypeSettings>(key: K, value: TypeSettings[K]) {
		settings = { ...settings, [key]: value === inheritedSettings[key] ? null : value };
	}

	const typeLabelOf = (slug: string | null) =>
		(slug && allTypes.find((t) => t.slug === slug)?.label) || slug || '';

	/** A field's name, from the type being edited or the parents it may be sharing with. */
	function fieldLabel(key: string): string {
		for (const type of [editingType, ...allTypes]) {
			const title = (type?.effective_schema as AttributesSchema | null | undefined)?.properties?.[
				key
			]?.title;
			if (title) return title;
		}
		return key;
	}

	/** Reload the lists after a change that can reach other types: a merge edits the parent. */
	async function undoDeletion(type: NodeTypeResponse) {
		const result = await restoreNodeType({ path: { node_type_id: type.id } });
		if (result.error || !result.data) {
			toast.error("Couldn't put the item type back", { description: errorMessage(result.error) });
			return;
		}
		const left = result.data.items.filter((item) => item.skipped.length > 0).length;
		toast.success('Item type put back', {
			description: left
				? `${left} ${left === 1 ? 'entry' : 'entries'} could not be put back.`
				: undefined
		});
		await refreshTypes();
	}

	async function refreshTypes() {
		const all = await fetchAllNodeTypes();
		if (all) {
			allTypes = all;
			allLoaded = true;
		}
		await list.load({ q: appliedQ });
	}

	async function save(choice?: { onClash: 'merge'; onDetach: 'keep' | 'drop' }) {
		const id = editingId;
		saving = true;
		if (id) {
			const result = await updateNodeType({
				path: { node_type_id: id },
				// null removes an icon, colour or parent; leaving the field out would keep it.
				body: {
					label,
					description: description || null,
					attributes_schema: schema,
					settings,
					icon,
					colour,
					...(parent !== savedParent ? { parent } : {}),
					...(choice ? { on_clash: choice.onClash, on_detach: choice.onDetach } : {})
				}
			});
			if (result.error || !result.data) {
				toast.error("Couldn't save changes", { description: errorMessage(result.error) });
			} else {
				setType(result.data);
				parentAsk = null;
				if (sourcesChanged(savedSources, sourceRows)) {
					const chosen = await setTypeSources({
						path: { node_type_id: id },
						body: sourcesRequest(
							sourceRows,
							liveFieldKeys(result.data.effective_schema as AttributesSchema | null)
						)
					});
					if (chosen.error || !chosen.data) {
						// The type is saved; the editor stays open so the sources can be tried again.
						toast.error("Saved the item type, but couldn't save its sources", {
							description: errorMessage(chosen.error)
						});
						saving = false;
						if (parent !== savedParent) await refreshTypes();
						return;
					}
				}
				editorOpen = false;
				toast.success('Item type updated');
				if (parent !== savedParent) await refreshTypes();
			}
		} else {
			const result = await createNodeType({
				body: {
					slug: slugify(label),
					label,
					description: description || undefined,
					attributes_schema: schema,
					settings,
					icon: icon ?? undefined,
					colour: colour ?? undefined,
					parent: parent ?? undefined
				}
			});
			if (result.error || !result.data) {
				toast.error("Couldn't create item type", { description: errorMessage(result.error) });
			} else {
				list.rows = [result.data, ...categories];
				editorOpen = false;
				if (sourceRows.length > 0) {
					const chosen = await setTypeSources({
						path: { node_type_id: result.data.id },
						body: sourcesRequest(sourceRows)
					});
					if (chosen.error || !chosen.data) {
						// The type exists; its sources can be chosen again from its editor.
						toast.error("Created the item type, but couldn't save its sources", {
							description: errorMessage(chosen.error)
						});
					}
				}
				toast.success('Item type created');
				if (parent) await refreshTypes();
				else if (allLoaded) allTypes = [result.data, ...allTypes];
			}
		}
		saving = false;
	}

	async function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		// Changing the parent of a type that exists can merge fields or take some away, which is
		// asked about first; the preview changes nothing and is the same rule the save applies.
		if (editingId && parent !== savedParent) {
			saving = true;
			const preview = await planParentChange({
				path: { node_type_id: editingId },
				body: { parent }
			});
			if (preview.error || !preview.data) {
				toast.error("Couldn't check the change", { description: errorMessage(preview.error) });
				saving = false;
				return;
			}
			const question = parentChangeQuestion(preview.data);
			if (question.kind === 'blocked') {
				toast.error("Can't change the parent type", {
					description:
						`${question.fields.map(fieldLabel).join(', ')} ${question.fields.length === 1 ? 'is' : 'are'} ` +
						'a different kind of field on the parent. Change one of them to match first.'
				});
				saving = false;
				return;
			}
			if (question.kind !== 'none') {
				parentAsk = question;
				saving = false;
				return;
			}
		}
		await save();
	}

	async function loadItemCounts() {
		const result = await countNodeTypes();
		if (result.error || !result.data) return;
		itemCounts = new Map(
			result.data.filter((row) => row.type !== null).map((row) => [row.type!, row.count])
		);
	}

	const itemCount = (cat: NodeTypeResponse) => itemCounts?.get(cat.slug) ?? 0;

	const fieldCount = (cat: NodeTypeResponse) =>
		Object.keys((cat.attributes_schema as AttributesSchema | null)?.properties ?? {}).length;

	// Searching only helps once the list is long enough to scan.
	const SEARCH_FROM = 8;
	// A parent that matches shows its subtypes, and a subtype that matches shows its parent. The
	// families come from every type, not from the pages loaded so far.
	const shown = $derived(appliedQ === '' ? categories : withFamilies(categories, allTypes));
	// Where a type's family is looked up: every type once they have loaded.
	const family = $derived(allLoaded ? allTypes : categories);

	async function handleDelete(cat: NodeTypeResponse) {
		const subtypes = allTypes.filter((t) => t.parent === cat.slug);
		if (subtypes.length > 0) {
			// A parent can only go once its subtypes have; say so instead of failing after the undo.
			toast.error(`Can't delete ${cat.label}`, {
				description: `It still has subtypes: ${subtypes.map((t) => t.label).join(', ')}. Delete them, or make them top-level types, first.`
			});
			return;
		}
		const inUse = await listNodes({ query: { type: cat.slug, limit: 1 } });
		const hasItems = (inUse.data?.length ?? 0) > 0;

		if (hasItems) {
			// Destructive - items will lose their item type. Require explicit confirmation.
			confirmTarget = cat;
			return;
		}

		// No items - optimistic removal with undo window
		dropType(cat.id);

		let undone = false;
		const timerId = setTimeout(async () => {
			if (undone) return;
			const result = await deleteNodeType({ path: { node_type_id: cat.id } });
			if (result.error) {
				restoreType(cat);
				toast.error("Couldn't delete item type", { description: errorMessage(result.error) });
			}
		}, 5000);

		toast('Item type deleted', {
			action: {
				label: 'Undo',
				onClick: () => {
					undone = true;
					clearTimeout(timerId);
					restoreType(cat);
				}
			},
			duration: 5000
		});
	}

	async function confirmDelete() {
		const cat = confirmTarget;
		if (!cat) return;
		deletingId = cat.id;
		const result = await deleteNodeType({ path: { node_type_id: cat.id } });
		if (result.error) {
			toast.error("Couldn't delete item type", { description: errorMessage(result.error) });
		} else {
			dropType(cat.id);
			// Its items lost the type, so this can be put back with them, from the toast.
			toast.success('Item type deleted', {
				action: { label: 'Undo', onClick: () => void undoDeletion(cat) },
				duration: 10000
			});
		}
		deletingId = null;
		confirmTarget = null;
	}

	$effect(() => {
		void fetchAllNodeTypes().then((all) => {
			if (all) {
				allTypes = all;
				allLoaded = true;
			}
		});
		void loadExampleIds().then((ids) => (exampleTypeIds = ids.itemTypes));
		void loadItemCounts();
	});

	// What was typed, once it has settled: a new search starts the list again from its first page.
	$effect(() => {
		const value = query.trim();
		const timer = setTimeout(() => (appliedQ = value), 300);
		return () => clearTimeout(timer);
	});

	$effect(() => {
		void list.load({ q: appliedQ }, { keepRows: true });
	});

	// Coming back online, or Retry in the banner, reloads a list that had failed.
	$effect(() => {
		void offlineController.retryCount;
		untrack(() => {
			if (loadFailed) void list.retry();
		});
	});
</script>

<svelte:head>
	<title>Item types - Menagerist</title>
</svelte:head>

<Page width="reading">
	<BackButton peer fallback={resolve('/settings')} />

	<div class="flex items-start justify-between gap-4">
		<div>
			<h1 class="font-heading text-3xl font-semibold tracking-tight">Item types</h1>
			<p class="mt-1 text-muted-foreground">
				Organise your items with types like "Film", "Person", or "Event".
			</p>
		</div>
		<IconButton label="New item type" variant="default" onclick={openCreate}>
			<Plus />
		</IconButton>
	</div>

	{#if query.trim() !== '' || hasMore || categories.length > SEARCH_FROM}
		<Input type="search" bind:value={query} placeholder="Search item types…" class="sm:max-w-sm" />
	{/if}

	{#if loading && categories.length === 0}
		<ListRowSkeleton count={3} tile />
	{:else if loadFailed}
		<LoadFailed what="your item types" onretry={() => void list.retry()} />
	{:else}
		{#if selected.length > 0}
			<div
				class="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-card px-3 py-2"
			>
				<p class="text-sm text-muted-foreground">
					{selected.length === 1 ? '1 item type' : `${selected.length} item types`} selected. The saved
					fields they use come with them.
				</p>
				<div class="flex gap-2">
					<Button
						variant="outline"
						class="pointer-coarse:h-11"
						disabled={exportBusy}
						onclick={() => selectedIds.clear()}
					>
						Clear
					</Button>
					<Button class="pointer-coarse:h-11" disabled={exportBusy} onclick={exportSelected}>
						<Download data-icon="inline-start" />
						Export {selected.length === 1 ? 'item type' : `${selected.length} item types`}
					</Button>
				</div>
			</div>
		{/if}
		{#if shown.length > 0}
			<ul class="divide-y rounded-xl border bg-card">
				{#each inFamilyOrder(shown) as cat (cat.id)}
					{const subtypeCount = $derived(family.filter((c) => c.parent === cat.slug).length)}
					{const look = $derived(appearanceOf(cat.slug, family))}
					{const underParent = $derived(!!cat.parent && shown.some((c) => c.slug === cat.parent))}
					<li
						class="flex items-center gap-2 px-3 py-2 sm:gap-3 {underParent
							? 'bg-muted/20 pl-6 sm:pl-10'
							: ''}"
					>
						<Checkbox
							aria-label="Select {cat.label}"
							checked={selectedIds.has(cat.id)}
							onCheckedChange={(on) => setSelected(cat.id, on)}
						/>
						<TypeIcon
							icon={look.icon}
							colour={look.colour}
							boxed
							class="size-8 rounded-lg text-base"
						/>
						<div class="min-w-0 flex-1">
							<!-- On a phone the slug drops under the name so the name keeps the row's width. -->
							<div class="flex flex-col items-start sm:flex-row sm:items-center sm:gap-2">
								<span class="max-w-full font-medium wrap-break-word sm:truncate">{cat.label}</span>
								{#if underParent}
									<span class="sr-only">, a subtype of {typeLabelOf(cat.parent ?? null)}</span>
								{/if}
								{#if subtypeCount > 0}
									<Badge variant="secondary" class="shrink-0">
										{subtypeCount === 1 ? '1 subtype' : `${subtypeCount} subtypes`}
									</Badge>
								{/if}
								{#if exampleTypeIds.has(cat.id)}
									<Badge variant="outline" class="shrink-0 text-muted-foreground">Example</Badge>
								{/if}
								<span class="max-w-full min-w-0 truncate font-mono text-xs text-muted-foreground">
									{cat.slug}
								</span>
							</div>
							{#if cat.description}
								<p class="truncate text-sm text-muted-foreground">{cat.description}</p>
							{/if}
							{#if itemCounts}
								{#if itemCount(cat) > 0}
									<a
										href="{resolve('/items')}?type={encodeURIComponent(cat.slug)}"
										data-testid="type-item-count"
										class="block truncate text-xs text-muted-foreground underline-offset-2 hover:underline"
									>
										{itemCount(cat) === 1 ? '1 item' : `${itemCount(cat).toLocaleString()} items`}
									</a>
								{:else}
									<p data-testid="type-item-count" class="truncate text-xs text-muted-foreground">
										No items yet
									</p>
								{/if}
							{/if}
						</div>
						<span class="hidden shrink-0 text-xs text-muted-foreground sm:inline">
							{fieldCount(cat) === 1 ? '1 field' : `${fieldCount(cat)} fields`}
						</span>
						{#if wide.current}
							<IconButton
								labelOnTouch={false}
								label="Export item type"
								disabled={exportBusy}
								onclick={() => handleExport(cat)}
							>
								<Download />
							</IconButton>
							<IconButton labelOnTouch={false} label="Edit item type" onclick={() => openEdit(cat)}>
								<Pencil />
							</IconButton>
							{#if auth.can('graph:node_type:delete')}
								<IconButton
									labelOnTouch={false}
									label="Delete item type"
									disabled={deletingId === cat.id}
									onclick={() => handleDelete(cat)}
								>
									<Trash2 />
								</IconButton>
							{/if}
						{:else}
							<!-- A phone has no room for three buttons beside the name, so they share one menu. -->
							<DropdownMenu.Root>
								<DropdownMenu.Trigger>
									{#snippet child({ props })}
										<Button
											{...props}
											type="button"
											variant="ghost"
											size="icon"
											class="shrink-0 pointer-coarse:size-11"
											aria-label="More actions for {cat.label}"
										>
											<MoreVertical class="size-4" />
										</Button>
									{/snippet}
								</DropdownMenu.Trigger>
								<DropdownMenu.Content align="end">
									<DropdownMenu.Item class="pointer-coarse:min-h-11" onSelect={() => openEdit(cat)}>
										<Pencil class="size-4" />
										Edit
									</DropdownMenu.Item>
									<DropdownMenu.Item
										class="pointer-coarse:min-h-11"
										disabled={exportBusy}
										onSelect={() => handleExport(cat)}
									>
										<Download class="size-4" />
										Export
									</DropdownMenu.Item>
									{#if auth.can('graph:node_type:delete')}
										<DropdownMenu.Item
											class="pointer-coarse:min-h-11"
											variant="destructive"
											disabled={deletingId === cat.id}
											onSelect={() => handleDelete(cat)}
										>
											<Trash2 class="size-4" />
											Delete
										</DropdownMenu.Item>
									{/if}
								</DropdownMenu.Content>
							</DropdownMenu.Root>
						{/if}
					</li>
				{/each}
			</ul>
		{:else if appliedQ !== '' && !loading}
			<p class="py-8 text-center text-sm text-muted-foreground">
				No item types match "{appliedQ}".
			</p>
		{/if}

		{#if categories.length === 0 && !loading && appliedQ === ''}
			<div class="flex flex-col items-center gap-3 py-12 text-center">
				<Tag class="size-10 text-muted-foreground/50" />
				<div>
					<p class="font-medium">No item types yet</p>
					<p class="text-sm text-muted-foreground">Create one to start organising your items.</p>
				</div>
			</div>
		{/if}
	{/if}

	<ListFoot
		{loading}
		{hasMore}
		failed={pageFailed}
		rows={shown.length}
		noun="item type"
		total={appliedQ === '' ? list.total : null}
		onload={() => void list.loadMore()}
		onretry={() => void list.retry()}
	/>
</Page>

<TypeEditorDialog
	open={editorOpen}
	title={editingId ? 'Edit item type' : 'New item type'}
	submitLabel={editingId ? 'Save' : 'Add item type'}
	busyLabel={editingId ? 'Saving…' : 'Adding…'}
	busy={saving}
	value={{
		label,
		description,
		schema,
		settings,
		icon,
		colour,
		parent,
		// Whether the sources differ from when the editor opened, not the rows themselves: they load
		// a moment after it opens, which is not a change the person made.
		sourcesChanged: sourcesChanged(savedSources, sourceRows)
	}}
	onSubmit={handleSubmit}
	onClose={() => (editorOpen = false)}
>
	<div class="space-y-1.5">
		<Label for="cat-label">Name</Label>
		<Input
			id="cat-label"
			bind:value={label}
			type="text"
			placeholder="e.g. Film, Person, Place"
			required
		/>
	</div>
	<div class="space-y-1.5">
		<Label for="cat-description">Description</Label>
		<Textarea id="cat-description" bind:value={description} placeholder="Optional description" />
	</div>
	<ParentTypeField bind:parent types={allTypes} editing={editingType} />
	<EnrichFromSection
		bind:rows={sourceRows}
		{providers}
		names={sourceNames}
		targets={mappingTargets(
			schema,
			(allTypes.find((t) => t.slug === parent)?.attributes_schema as AttributesSchema | null) ??
				null
		)}
		inheritsFrom={parent ? typeLabelOf(parent) : null}
		showPicture={chosen.source_picture}
		onshowpicturechange={(show) => choose('source_picture', show)}
	/>
	<TypeAppearanceFields
		bind:icon
		bind:colour
		inherited={parent ? appearanceOf(parent, allTypes) : null}
	/>
	<div class="flex items-start gap-2 text-sm" data-testid="connections-first">
		<Checkbox
			id="cat-connections-first"
			class="mt-0.5"
			checked={chosen.connections_first}
			onCheckedChange={(on) => choose('connections_first', on === true)}
		/>
		<div class="space-y-0.5">
			<Label for="cat-connections-first" class="font-medium">
				Show connections before the fields
			</Label>
			<p class="text-xs text-muted-foreground">
				For items the connections say most about, such as a signature: who signed it and what it is
				on. The name and description stay first.
			</p>
		</div>
	</div>
	<div class="flex items-start gap-2 text-sm" data-testid="enrich-pictures">
		<Checkbox
			id="cat-enrich-pictures"
			class="mt-0.5"
			checked={chosen.enrich_pictures}
			onCheckedChange={(on) => choose('enrich_pictures', on === true)}
		/>
		<div class="space-y-0.5">
			<Label for="cat-enrich-pictures" class="font-medium">
				Keep a source's picture when filling in from your sources
			</Label>
			<p class="text-xs text-muted-foreground">
				The one-click fill keeps the first picture a source allows as the cover of an item that has
				none. Reviewing still lets you pick each picture.
			</p>
		</div>
	</div>
	<div class="flex items-start gap-2 text-sm" data-testid="sources-panel-setting">
		<Checkbox
			id="cat-sources-panel"
			class="mt-0.5"
			checked={chosen.sources_panel}
			onCheckedChange={(on) => choose('sources_panel', on === true)}
		/>
		<div class="space-y-0.5">
			<Label for="cat-sources-panel" class="font-medium">Show what your sources say</Label>
			<p class="text-xs text-muted-foreground">
				An item's page lists what each linked source said when it was last read, with a button to
				add it. Each person can also turn it off in Preferences.
			</p>
		</div>
	</div>
	<div class="grid gap-3 sm:grid-cols-2" data-testid="card-look">
		<div class="space-y-1.5">
			<Label for="cat-card-style">Card style</Label>
			<NativeSelect
				id="cat-card-style"
				value={chosen.card_style}
				onchange={(e) =>
					choose('card_style', (e.target as HTMLSelectElement).value as TypeSettings['card_style'])}
			>
				<NativeSelectOption value="standard">Standard</NativeSelectOption>
				<NativeSelectOption value="picture">Picture only</NativeSelectOption>
			</NativeSelect>
			<p class="text-xs text-muted-foreground">
				Picture only fills the card with the picture and shows the name over it. Items without a
				picture keep the standard card.
			</p>
		</div>
		<div class="space-y-1.5">
			<Label for="cat-card-fit">Card pictures</Label>
			<NativeSelect
				id="cat-card-fit"
				value={chosen.card_fit}
				onchange={(e) =>
					choose('card_fit', (e.target as HTMLSelectElement).value as TypeSettings['card_fit'])}
			>
				<NativeSelectOption value="fill">Fill the card (cropped)</NativeSelectOption>
				<NativeSelectOption value="fit">Show the whole picture</NativeSelectOption>
			</NativeSelect>
			<p class="text-xs text-muted-foreground">
				Whole pictures suit posters and covers that should not be cropped.
			</p>
		</div>
	</div>
	{#key schemaRevision}
		<SchemaEditor
			bind:schema
			typeId={editingId ?? undefined}
			typeKind={editingId ? 'node' : undefined}
			highlights
			fieldFlags
		/>
	{/key}
	{#if editingType}
		<SubtypeSharedFields
			type={editingType}
			types={allTypes}
			onpromoted={handleSubtypeFieldPromoted}
		/>
		<ItemTypeExtraDetails type={editingType} onpromoted={handlePromoted} />
	{/if}
	{#if editingId}
		<TypeHistory
			kind="item"
			typeId={editingId}
			onchanged={() => {
				editorOpen = false;
				void refreshTypes();
			}}
		/>
	{/if}
</TypeEditorDialog>

<ParentChangeDialog
	open={parentAsk !== null}
	question={parentAsk}
	typeLabel={label}
	previousLabel={typeLabelOf(savedParent)}
	parentLabel={typeLabelOf(parent)}
	fieldLabels={fieldLabel}
	busy={saving}
	onconfirm={(choice) => void save(choice)}
	oncancel={() => (parentAsk = null)}
/>

<ConfirmDialog
	open={confirmTarget !== null}
	title="Delete item type?"
	description={confirmTarget
		? `Items using "${confirmTarget.label}" will lose this item type.`
		: undefined}
	busy={deletingId !== null}
	busyLabel="Deleting…"
	confirmLabel="Delete anyway"
	onOpenChange={(v) => {
		if (!v) confirmTarget = null;
	}}
	onConfirm={confirmDelete}
/>
<ExportFlow
	bind:request={exportRequest}
	bind:busy={exporting}
	onsaved={() => exportingSelection && selectedIds.clear()}
/>

<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import { resolve } from '$app/paths';
	import {
		ArrowLeft,
		ArrowLeftRight,
		ArrowRight,
		Download,
		Pencil,
		Plus,
		Trash2
	} from '@lucide/svelte';
	import ListRowSkeleton from '$lib/components/list-row-skeleton.svelte';
	import ListFoot from '$lib/components/list-foot.svelte';
	import { PagedList } from '$lib/paged-list.svelte';
	import { untrack } from 'svelte';
	import { itemsUsingConnection } from '$lib/query/items-page';
	import { toast } from 'svelte-sonner';
	import {
		listEdges,
		listEdgeTypes,
		createEdgeType,
		updateEdgeType,
		deleteEdgeType,
		restoreEdgeType,
		type EdgeTypeResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage } from '$lib/api/errors';
	import ExportFlow from '$lib/components/export-flow.svelte';
	import type { ExportRequest } from '$lib/preset-packs';
	import { SvelteSet } from 'svelte/reactivity';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { slugify } from '$lib/utils.js';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { auth } from '$lib/auth.svelte.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { Textarea } from '$lib/components/ui/textarea/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import BackButton from '$lib/components/back-button.svelte';
	import IconButton from '$lib/components/icon-button.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { offlineController } from '$lib/offline.svelte.js';
	import TypeEditorDialog from '$lib/components/type-editor-dialog.svelte';
	import TypeHistory from '$lib/components/type-history.svelte';
	import SchemaEditor from '$lib/components/schema-editor.svelte';
	import ItemTypeLimit from '$lib/components/item-type-limit.svelte';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import ParentTypeField from '$lib/components/parent-type-field.svelte';
	import { asApplied, familyLabel, fetchAllEdgeTypes, subtypesOf } from '$lib/edge-types';
	import { limitEnds } from '$lib/connection-limits';
	import type { AttributesSchema } from '$lib/schema-types';
	import { settleSchema } from '$lib/schema-editor-items';

	const PAGE_SIZE = 50;

	const list = new PagedList<EdgeTypeResponse, null>(({ after }) =>
		listEdgeTypes({ query: { after, limit: PAGE_SIZE } })
	);
	const relTypes = $derived(list.rows);
	const loading = $derived(list.loading);
	const hasMore = $derived(list.hasMore);
	const loadFailed = $derived(list.failed);
	// A later page that would not load: the list says so and offers Try again (#588).
	const pageFailed = $derived(list.nextFailed);

	// How many connections each type has, so a type nothing uses says so and its links never open an
	// empty list. Read one type at a time as the rows arrive; a count that would not load shows none.
	let uses = $state<Record<string, number>>({});
	async function countUses(slug: string) {
		const result = await listEdges({ query: { type: slug, limit: 1 } });
		const total = Number.parseInt(result.response?.headers.get('total-count') ?? '', 10);
		if (!Number.isNaN(total)) uses = { ...uses, [slug]: total };
	}
	$effect(() => {
		for (const type of relTypes) {
			if (!(type.slug in untrack(() => uses))) void countUses(type.slug);
		}
	});

	// One editor serves both creating (editingId null) and editing.
	let editorOpen = $state(false);
	let editingId = $state<string | null>(null);
	let label = $state('');
	let reverseLabel = $state('');
	let description = $state('');
	let directional = $state(true);
	let holder = $state<EdgeTypeResponse['holder']>('none');
	let sourceTypes = $state<string[]>([]);
	let targetTypes = $state<string[]>([]);
	// The item types to choose from, read when the editor first opens.
	let itemTypes = $state<NodeTypeResponse[]>([]);
	let itemTypesRead = false;
	const itemTypeLabels = $derived(new Map(itemTypes.map((t) => [t.slug, t.label])));

	async function readItemTypes() {
		if (itemTypesRead) return;
		itemTypesRead = true;
		const all = await fetchAllNodeTypes();
		if (all) itemTypes = all;
		else itemTypesRead = false;
	}
	void readItemTypes();
	let schema = $state<AttributesSchema | null>(null);
	let parent = $state<string | null>(null);
	// Every connection type, for the parent picker and for naming a subtype after its parent.
	let allTypes = $state<EdgeTypeResponse[]>([]);
	const editingType = $derived(allTypes.find((t) => t.id === editingId) ?? null);
	const parentType = $derived(parent ? allTypes.find((t) => t.slug === parent) : undefined);

	async function readAllTypes() {
		allTypes = (await fetchAllEdgeTypes()) ?? allTypes;
	}
	void readAllTypes();
	let saving = $state(false);

	let exportRequest = $state<ExportRequest | null>(null);
	let exporting = $state(false);
	const exportBusy = $derived(exporting || exportRequest !== null);
	// Whether the export under way is of the selection, which is cleared once it is saved.
	let exportingSelection = false;
	const selectedIds = new SvelteSet<string>();
	// Read from the list so a type that has gone leaves the selection.
	const selected = $derived(relTypes.filter((et) => selectedIds.has(et.id)));

	/** Save the types, with the lists they use, as one file someone else can import. */
	function exportTypes(types: EdgeTypeResponse[], name: string) {
		if (exportBusy) return;
		exportRequest = { body: { relationship_type_ids: types.map((et) => et.id) }, name };
	}

	function handleExport(et: EdgeTypeResponse) {
		exportingSelection = false;
		exportTypes([et], et.label);
	}

	function exportSelected() {
		if (selected.length === 0) return;
		exportingSelection = true;
		exportTypes(selected, 'Connection types');
	}

	function setSelected(id: string, on: boolean) {
		if (on) selectedIds.add(id);
		else selectedIds.delete(id);
	}

	// Only an existing type's slug can be edited; a new one takes its label's.
	let slug = $state('');

	function openCreate() {
		editingId = null;
		slug = '';
		label = '';
		reverseLabel = '';
		description = '';
		directional = true;
		holder = 'none';
		sourceTypes = [];
		targetTypes = [];
		schema = null;
		parent = null;
		editorOpen = true;
		void readItemTypes();
		void readAllTypes();
	}

	function openEdit(et: EdgeTypeResponse) {
		editingId = et.id;
		slug = et.slug;
		label = et.label;
		reverseLabel = et.reverse_label ?? '';
		description = et.description ?? '';
		directional = et.directional;
		holder = et.holder;
		sourceTypes = [...et.source_types];
		targetTypes = [...et.target_types];
		parent = et.parent ?? null;
		// As the schema editor will write it, so opening the editor is not a change.
		schema = settleSchema((et.attributes_schema as AttributesSchema | null) ?? null, 'connection');
		editorOpen = true;
		void readItemTypes();
		void readAllTypes();
	}

	async function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		if (editingId) {
			const id = editingId;
			const before = relTypes.find((et) => et.id === id)?.slug ?? slug;
			const result = await updateEdgeType({
				path: { edge_type_id: id },
				body: {
					slug: slugify(slug) === before ? undefined : slug,
					label,
					reverse_label: reverseLabel || null,
					description: description || null,
					directional,
					holder: directional ? holder : 'none',
					source_types: sourceTypes,
					target_types: targetTypes,
					attributes_schema: schema,
					parent
				}
			});
			if (result.error || !result.data) {
				toast.error("Couldn't save changes", { description: errorMessage(result.error) });
			} else {
				// Subtypes name their parent by its slug, so a rename moves them too.
				list.rows = relTypes.map((et) => {
					if (et.id === id) return result.data!;
					return et.parent === before ? { ...et, parent: result.data!.slug } : et;
				});
				editorOpen = false;
				toast.success('Saved');
				void readAllTypes();
			}
		} else {
			const result = await createEdgeType({
				body: {
					slug: slugify(label),
					label,
					reverse_label: reverseLabel || undefined,
					description: description || undefined,
					directional,
					holder: directional ? holder : 'none',
					source_types: sourceTypes,
					target_types: targetTypes,
					attributes_schema: schema,
					parent: parent ?? undefined
				}
			});
			if (result.error || !result.data) {
				toast.error("Couldn't create connection type", {
					description: errorMessage(result.error)
				});
			} else {
				list.rows = [result.data, ...relTypes];
				editorOpen = false;
				toast.success('Connection type created');
				void readAllTypes();
			}
		}
		saving = false;
	}

	async function handleDelete(et: EdgeTypeResponse) {
		const subtypes = subtypesOf(et.slug, allTypes);
		if (subtypes.length > 0) {
			toast.error(`${et.label} has subtypes`, {
				description: `Move or delete ${subtypes.map((t) => t.label).join(', ')} first.`
			});
			return;
		}
		list.rows = relTypes.filter((r) => r.id !== et.id);
		const result = await deleteEdgeType({ path: { edge_type_id: et.id } });
		if (result.error) {
			list.rows = [et, ...relTypes];
			if (result.response?.status === 409) {
				toast.error("Can't delete - connections still use this type", {
					description: 'Remove those connections first, or keep this connection type.'
				});
			} else {
				toast.error("Couldn't delete connection type", { description: errorMessage(result.error) });
			}
			return;
		}
		void readAllTypes();
		toast.success('Connection type deleted', {
			action: { label: 'Undo', onClick: () => void undoDeletion(et) },
			duration: 10000
		});
	}

	async function undoDeletion(et: EdgeTypeResponse) {
		const result = await restoreEdgeType({ path: { edge_type_id: et.id } });
		if (result.error) {
			toast.error("Couldn't put the connection type back", {
				description: errorMessage(result.error)
			});
			return;
		}
		toast.success('Connection type put back');
		await Promise.all([list.load(null, { keepRows: true }), readAllTypes()]);
	}

	$effect(() => {
		void list.load(null, { keepRows: true });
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
	<title>Connection types - Menagerist</title>
</svelte:head>

{#snippet usage(et: EdgeTypeResponse)}
	{const count = $derived(uses[et.slug])}
	{#if count === 0}
		<p class="text-xs text-muted-foreground">Not used yet</p>
	{:else if count !== undefined}
		<p class="flex flex-wrap gap-x-3 text-xs">
			<a
				class="rounded-sm text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
				href={resolve(`/library/connections?type=${et.slug}` as '/')}
			>
				Show {count === 1 ? '1 connection' : `${count} connections`}
			</a>
			<a
				class="rounded-sm text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
				href={resolve(itemsUsingConnection(et.slug) as '/')}
			>
				Show items
			</a>
		</p>
	{/if}
{/snippet}

<Page width="reading">
	<BackButton peer fallback={resolve('/settings')} />

	<div class="flex flex-wrap items-start justify-between gap-4">
		<div>
			<h1 class="font-heading text-3xl font-semibold tracking-tight">Connection types</h1>
			<p class="mt-1 text-muted-foreground">
				Define how items connect - "Directed by", "Signed by", "Part of".
			</p>
		</div>
		<IconButton label="New connection type" variant="default" onclick={openCreate}>
			<Plus />
		</IconButton>
	</div>

	{#if loading && relTypes.length === 0}
		<ListRowSkeleton count={3} />
	{:else if loadFailed}
		<LoadFailed what="your connection types" onretry={() => void list.retry()} />
	{:else}
		{#if selected.length > 0}
			<div
				class="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-card px-3 py-2"
			>
				<p class="text-sm text-muted-foreground">
					{selected.length === 1 ? '1 connection type' : `${selected.length} connection types`}
					selected. The saved fields they use come with them.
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
						Export {selected.length === 1
							? 'connection type'
							: `${selected.length} connection types`}
					</Button>
				</div>
			</div>
		{/if}
		{#if relTypes.length > 0}
			<ul class="divide-y rounded-xl border bg-card">
				{#each relTypes as et (et.id)}
					{const ends = $derived(limitEnds(asApplied([et])[0], itemTypeLabels))}
					<li class="flex items-center gap-3 px-3 py-2">
						<Checkbox
							aria-label="Select {familyLabel(et, allTypes)}"
							checked={selectedIds.has(et.id)}
							onCheckedChange={(on) => setSelected(et.id, on)}
						/>
						<div class="min-w-0 flex-1">
							<div class="flex items-center gap-2">
								<span class="truncate font-medium">{familyLabel(et, allTypes)}</span>
								{#if et.reverse_label}
									<span class="flex min-w-0 items-center gap-1 text-sm text-muted-foreground">
										<ArrowLeft class="size-3.5 shrink-0" aria-hidden="true" />
										<span class="sr-only">Reverse:</span>
										<span class="truncate">{et.reverse_label}</span>
									</span>
								{/if}
								<span class="shrink-0 font-mono text-xs text-muted-foreground">{et.slug}</span>
							</div>
							{#if et.description}
								<p class="truncate text-sm text-muted-foreground">{et.description}</p>
							{/if}
							{@render usage(et)}
							{#if ends}
								<p class="truncate text-xs text-muted-foreground">
									Joins {ends[0]}
									<ArrowRight class="inline size-3 align-[-1px]" aria-hidden="true" />
									<span class="sr-only">to</span>
									{ends[1]}
								</p>
							{/if}
						</div>
						<Badge variant="outline" class="hidden shrink-0 sm:inline-flex">
							{#if et.directional}
								Directional <ArrowRight aria-hidden="true" />
							{:else}
								Symmetric <ArrowLeftRight aria-hidden="true" />
							{/if}
						</Badge>
						<IconButton
							labelOnTouch={false}
							label="Export connection type"
							disabled={exportBusy}
							onclick={() => handleExport(et)}
						>
							<Download />
						</IconButton>
						<IconButton
							labelOnTouch={false}
							label="Edit connection type"
							onclick={() => openEdit(et)}
						>
							<Pencil />
						</IconButton>
						{#if auth.can('graph:edge_type:delete')}
							<IconButton
								labelOnTouch={false}
								label="Delete connection type"
								onclick={() => handleDelete(et)}
							>
								<Trash2 />
							</IconButton>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#if relTypes.length === 0 && !loading}
			<div class="flex flex-col items-center gap-3 py-12 text-center">
				<ArrowLeftRight class="size-10 text-muted-foreground/50" />
				<div>
					<p class="font-medium">No connection types yet</p>
					<p class="text-sm text-muted-foreground">
						Connections still work - connection types just add labels and meaning.
					</p>
				</div>
			</div>
		{/if}
	{/if}

	<ListFoot
		{loading}
		{hasMore}
		failed={pageFailed}
		rows={relTypes.length}
		noun="connection type"
		total={list.total}
		onload={() => void list.loadMore()}
		onretry={() => void list.retry()}
	/>
</Page>

<TypeEditorDialog
	open={editorOpen}
	title={editingId ? 'Edit connection type' : 'New connection type'}
	submitLabel={editingId ? 'Save' : 'Add connection type'}
	busyLabel={editingId ? 'Saving…' : 'Adding…'}
	busy={saving}
	value={{
		slug,
		label,
		reverseLabel,
		description,
		directional,
		holder,
		sourceTypes,
		targetTypes,
		schema,
		parent
	}}
	onSubmit={handleSubmit}
	onClose={() => (editorOpen = false)}
>
	<div class="space-y-1.5">
		<Label for="rel-label">Label</Label>
		<Input
			id="rel-label"
			bind:value={label}
			type="text"
			placeholder="e.g. Directed by, Related to"
			required
		/>
	</div>
	<div class="space-y-1.5">
		<Label for="rel-reverse">Reverse label</Label>
		<Input
			id="rel-reverse"
			bind:value={reverseLabel}
			type="text"
			placeholder="e.g. Director of (optional)"
		/>
	</div>
	{#if editingId}
		<div class="space-y-1.5">
			<Label for="rel-slug">Slug</Label>
			<Input
				id="rel-slug"
				bind:value={slug}
				type="text"
				class="font-mono"
				aria-describedby="rel-slug-help"
				maxlength={100}
				required
			/>
			<p id="rel-slug-help" class="text-xs text-muted-foreground">
				{#if slug && slugify(slug) !== slug}Saved as <span class="font-mono">
						{slugify(slug)}
					</span>.{/if}
				Its name in the API and in exports. Changing it takes your connections, subtypes and smart collections
				with it; anything outside the app that uses the old one needs changing by hand.
			</p>
		</div>
	{/if}
	<ParentTypeField bind:parent types={allTypes} editing={editingType} kind="connection" />
	<div class="space-y-1.5">
		<Label for="rel-description">Description</Label>
		<Textarea id="rel-description" bind:value={description} placeholder="Optional description" />
	</div>
	<div class="flex items-center gap-2">
		<input
			id="rel-directional"
			type="checkbox"
			bind:checked={directional}
			class="h-4 w-4 rounded border-input accent-primary"
		/>
		<div>
			<Label for="rel-directional">Directional</Label>
			<p class="text-xs text-muted-foreground">Uncheck if it reads the same both ways</p>
		</div>
	</div>
	{#if directional}
		<div class="space-y-1.5">
			<Label for="rel-holder">Holds</Label>
			<NativeSelect.Root id="rel-holder" bind:value={holder} class="w-full">
				<NativeSelect.Option value="none">Neither holds the other</NativeSelect.Option>
				<NativeSelect.Option value="source">
					The item it starts from holds the other (as Contains)
				</NativeSelect.Option>
				<NativeSelect.Option value="target">
					The item it points to holds the other (as Located in)
				</NativeSelect.Option>
			</NativeSelect.Root>
			<p class="text-xs text-muted-foreground">
				Shows what is inside an item, and where it is, on its page.
			</p>
		</div>
	{/if}
	<div class="grid gap-3 sm:grid-cols-2">
		<ItemTypeLimit
			legend="Starts from"
			options={itemTypes}
			bind:selected={sourceTypes}
			inherited={parentType ? { from: parentType.label, slugs: parentType.source_types } : null}
		/>
		<ItemTypeLimit
			legend="Points to"
			options={itemTypes}
			bind:selected={targetTypes}
			inherited={parentType ? { from: parentType.label, slugs: parentType.target_types } : null}
		/>
	</div>
	<SchemaEditor
		bind:schema
		typeId={editingId ?? undefined}
		typeKind="edge"
		highlights
		highlightList="connection"
	/>
	{#if editingId}
		<TypeHistory
			kind="connection"
			typeId={editingId}
			onchanged={() => {
				editorOpen = false;
				void readAllTypes();
			}}
		/>
	{/if}
</TypeEditorDialog>
<ExportFlow
	bind:request={exportRequest}
	bind:busy={exporting}
	onsaved={() => exportingSelection && selectedIds.clear()}
/>

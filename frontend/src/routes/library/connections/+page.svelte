<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import BackButton from '$lib/components/back-button.svelte';
	import ListTable from '$lib/components/list-table.svelte';
	import { SvelteURL } from 'svelte/reactivity';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ArrowLeftRight, ArrowRight, ListChecks, Pencil, Trash2, X } from '@lucide/svelte';
	import {
		deleteEdge,
		getNode,
		listEdges,
		listNodes,
		type EdgeResponse,
		type EdgeSort,
		type EdgeTypeResponse,
		type NodeResponse,
		restoreEdge,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { asApplied, familyLabel, fetchAllEdgeTypes } from '$lib/edge-types';
	import EditConnectionDialog from '$lib/components/edit-connection-dialog.svelte';
	import IconButton from '$lib/components/icon-button.svelte';
	import { toast } from 'svelte-sonner';
	import { networkAwareError } from '$lib/api/errors';
	import SelectionBar from '$lib/components/selection-bar.svelte';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Selection } from '$lib/selection.svelte';
	import { SELECTION_LIMIT } from '$lib/selection.svelte';
	import { SELECTION_FULL_MESSAGE } from '$lib/bulk-actions';
	import { auth } from '$lib/auth.svelte.js';
	import NodeSummary from '$lib/components/node-summary.svelte';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { typeLook } from '$lib/item-type-look';
	import { showsSourcePicture } from '$lib/type-inheritance';
	import NodeCover from '$lib/components/node-cover.svelte';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { formatRelativeTime } from '$lib/format-date';
	import { nextSort, sortQuery, type TableSort } from '$lib/table-sort';
	import type { AttributesSchema } from '$lib/schema-types';
	import { PagedList } from '$lib/paged-list.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import * as Table from '$lib/components/ui/table/index.js';

	// Every connection as a row: "Roald Dahl · Written by · Matilda". It is the same
	// connections an item shows, listed together so they can be narrowed to one type or one item.
	const PAGE_SIZE = 50;

	const typeParam = $derived(page.url.searchParams.get('type') ?? '');
	const itemParam = $derived(page.url.searchParams.get('item') ?? '');
	const textParam = $derived(page.url.searchParams.get('q') ?? '');

	let sort = $state<TableSort<EdgeSort> | null>(null);
	let types = $state<EdgeTypeResponse[]>([]);
	// Each type as a connection of it is shown: with the fields it takes from its parent.
	const typesBySlug = $derived(new Map(asApplied(types).map((type) => [type.slug, type])));
	void fetchAllEdgeTypes().then((all) => {
		if (all) types = all;
	});

	// The item types, for the icon an item shows where it has no picture.
	let itemTypes = $state<NodeTypeResponse[]>([]);
	void fetchAllNodeTypes().then((all) => {
		if (all) itemTypes = all;
	});

	// The items at the ends of the rows shown, read for each page.
	let items = $state<Record<string, NodeResponse>>({});
	async function readNames(rows: readonly EdgeResponse[]) {
		const wanted = [...new Set(rows.flatMap((row) => [row.source_id, row.target_id]))].filter(
			(id) => !(id in items)
		);
		if (wanted.length === 0) return;
		const found = await listNodes({ query: { id: wanted, limit: wanted.length } });
		const next = { ...items };
		for (const node of found.data ?? []) next[node.id] = node;
		items = next;
	}

	const list = new PagedList<
		EdgeResponse,
		{ type: string; item: string; text: string; sort: TableSort<EdgeSort> | null }
	>(
		async ({ after, params }) => {
			const result = await listEdges({
				query: {
					after,
					limit: PAGE_SIZE,
					...(params.type && { type: params.type }),
					...(params.item && { node_id: params.item }),
					...(params.text && { q: params.text }),
					...sortQuery(params.sort)
				}
			});
			if (result.data) void readNames(result.data);
			return result;
		},
		{ mode: 'page' }
	);

	$effect(() => {
		const params = { type: typeParam, item: itemParam, text: textParam, sort };
		untrack(() => void list.load(params, { keepRows: true }));
	});

	// The item the list is narrowed to, named in a chip that clears it.
	let itemName = $state('');
	$effect(() => {
		const id = itemParam;
		itemName = '';
		if (!id) return;
		let current = true;
		void getNode({ path: { node_id: id } }).then((result) => {
			if (current && result.data) itemName = result.data.name;
		});
		return () => {
			current = false;
		};
	});

	// What is typed in the search box, put in the address a moment after typing stops.
	let search = $state(untrack(() => textParam));
	$effect(() => {
		const typed = search.trim();
		if (typed === untrack(() => textParam)) return;
		const timer = setTimeout(() => narrow('q', typed), 300);
		return () => clearTimeout(timer);
	});

	// The connection being edited, and what opened it so focus can go back.
	let editing = $state<EdgeResponse | null>(null);
	let editTrigger = $state.raw<HTMLElement | null>(null);
	const editingType = $derived(editing ? typesBySlug.get(editing.type) : undefined);
	const editHeading = $derived(
		editing
			? [
					items[editing.source_id]?.name,
					editingType?.label ?? editing.type,
					items[editing.target_id]?.name
				]
					.filter(Boolean)
					.join(' · ')
			: ''
	);

	// Bulk selection, kept across searches and filters and ended with the page.
	const selection = new Selection({ onlimit: () => toast.info(SELECTION_FULL_MESSAGE) });
	const canSelect = $derived(auth.can('graph:item:write'));
	const rowIds = $derived(list.rows.map((row) => row.id));
	const visibleSelected = $derived(rowIds.filter((id) => selection.has(id)).length);

	function toggleVisible() {
		if (visibleSelected === rowIds.length) selection.deselectAll(rowIds);
		else selection.selectAll(rowIds);
	}

	/** Remove connections, one request each, with a single Undo that brings them all back. */
	async function removeMany(edges: EdgeResponse[], picked = false) {
		const ids = new Set(edges.map((edge) => edge.id));
		list.rows = list.rows.filter((row) => !ids.has(row.id));
		const results = await Promise.all(
			edges.map((edge) => deleteEdge({ path: { edge_id: edge.id } }))
		);
		const removed = edges.filter((_, i) => !results[i].error);
		const failed = results.find((result) => result.error);
		if (failed) {
			const { title, description } = networkAwareError(failed);
			toast.error(title, { description });
		}
		selection.drop(edges.map((edge) => edge.id));
		if (removed.length > 0) {
			toast(removed.length === 1 ? 'Connection removed' : `${removed.length} connections removed`, {
				action: {
					label: 'Undo',
					onClick: async () => {
						const back = await Promise.all(
							removed.map((edge) => restoreEdge({ path: { edge_id: edge.id } }))
						);
						// Undo picks them again, as it does on the item lists.
						for (const [i, edge] of removed.entries()) {
							if (picked && !back[i].error) selection.toggle(edge.id);
						}
						const bad = back.find((result) => result.error);
						if (bad) {
							const { title, description } = networkAwareError(bad);
							toast.error(title, { description });
						}
						void list.refresh();
					}
				},
				duration: 5000
			});
		}
		void list.refresh();
	}

	const remove = (edge: EdgeResponse) => removeMany([edge]);
	const removeSelected = () =>
		removeMany(
			list.rows.filter((row) => selection.has(row.id)),
			true
		);

	function narrow(key: 'type' | 'item' | 'q', value: string) {
		const url = new SvelteURL(page.url);
		if (value) url.searchParams.set(key, value);
		else url.searchParams.delete(key);
		void goto(resolve(`${page.url.pathname}${url.search}` as '/'), {
			replaceState: true,
			keepFocus: true,
			noScroll: true
		});
	}

	const empty = $derived(
		typeParam || itemParam || textParam
			? 'No connections match.'
			: 'No connections yet. Connect one item to another from its page.'
	);
</script>

<svelte:head>
	<title>Connections - Menagerist</title>
</svelte:head>

<!-- What the connection is: its name with which way it runs, how the other end reads it, and the
	details its type highlights. -->
{#snippet connection(edge: EdgeResponse)}
	{@const type = typesBySlug.get(edge.type)}
	{@const back = type?.reverse_label ?? null}
	<span class="block min-w-0">
		<span class="flex items-center gap-1.5 font-medium">
			{type ? familyLabel(type, types) : edge.type}
			{#if type?.directional}
				<ArrowRight class="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
				<span class="sr-only">from the first item to the second</span>
			{:else if type}
				<ArrowLeftRight class="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
				<span class="sr-only">both ways</span>
			{/if}
		</span>
		{#if back}
			<span class="block text-xs text-muted-foreground">Read the other way: {back}</span>
		{:else if type && !type.directional}
			<span class="block text-xs text-muted-foreground">Reads the same both ways</span>
		{/if}
		{#if type?.attributes_schema}
			<NodeSummary
				attributes={edge.attributes ?? {}}
				schema={type.attributes_schema as AttributesSchema}
				surface="connection"
				size="sm"
				wrap
			/>
		{/if}
	</span>
{/snippet}

{#snippet pick(edge: EdgeResponse)}
	<span class="flex size-8 items-center justify-center pointer-coarse:size-11">
		<Checkbox
			checked={selection.has(edge.id)}
			onCheckedChange={() => selection.toggle(edge.id)}
			aria-label="Select this connection"
		/>
	</span>
{/snippet}

{#snippet actions(edge: EdgeResponse)}
	<span class="inline-flex gap-0.5">
		<IconButton
			labelOnTouch={false}
			label="Edit connection"
			onclick={(e: MouseEvent) => {
				editTrigger = e.currentTarget as HTMLElement;
				editing = edge;
			}}
		>
			<Pencil />
		</IconButton>
		<IconButton labelOnTouch={false} label="Remove connection" onclick={() => remove(edge)}>
			<Trash2 />
		</IconButton>
	</span>
{/snippet}

{#snippet end(id: string)}
	{@const item = items[id]}
	{@const look = typeLook(item?.type, itemTypes)}
	<a
		href={resolve('/items/[id]', { id })}
		class="flex min-w-0 items-center gap-2.5 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
	>
		<span class="size-10 shrink-0 overflow-hidden rounded-lg bg-muted">
			<NodeCover
				nodeId={id}
				thumbnailUrl={item?.cover_thumbnail_url ?? null}
				sourcePicture={showsSourcePicture(item?.type, itemTypes)
					? (item?.source_picture ?? null)
					: null}
				class="size-full"
			>
				<span class="flex size-full items-center justify-center">
					<TypeIcon icon={look?.icon} colour={look?.colour} class="text-lg" />
				</span>
			</NodeCover>
		</span>
		<span class="min-w-0">
			<span
				class="block truncate underline decoration-muted-foreground decoration-dotted underline-offset-4 hover:decoration-solid"
			>
				{item?.name ?? '…'}
			</span>
			{#if look}<span class="block truncate text-xs text-muted-foreground">{look.label}</span>{/if}
		</span>
	</a>
{/snippet}

<Page width="reading">
	<BackButton peer fallback={resolve('/settings')} />
	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Connections</h1>
		<p class="mt-1 text-muted-foreground">Every connection between your items, in one list.</p>
	</div>

	<div class="flex flex-wrap items-end gap-3">
		<div class="min-w-48 flex-1 space-y-1.5">
			<Label for="connections-search">Search connections</Label>
			<Input
				id="connections-search"
				type="search"
				bind:value={search}
				placeholder="A name, a type or a detail"
				autocomplete="off"
			/>
		</div>
		<div class="space-y-1.5">
			<Label for="connections-type">Connection type</Label>
			<NativeSelect
				id="connections-type"
				class="w-56"
				value={typeParam}
				onchange={(e) => narrow('type', e.currentTarget.value)}
			>
				<NativeSelectOption value="">All types</NativeSelectOption>
				{#each types as type (type.slug)}
					<NativeSelectOption value={type.slug}>{type.label}</NativeSelectOption>
				{/each}
			</NativeSelect>
		</div>
		{#if canSelect && list.rows.length > 0}
			<Button
				variant={selection.active ? 'secondary' : 'outline'}
				aria-pressed={selection.active}
				onclick={() => (selection.active ? selection.exit() : selection.enter())}
			>
				<ListChecks />
				Select
			</Button>
		{/if}
		{#if itemParam}
			<Button variant="outline" onclick={() => narrow('item', '')}>
				Connections of {itemName || 'this item'}
				<X class="size-4" aria-hidden="true" />
				<span class="sr-only">Show every item's</span>
			</Button>
		{/if}
	</div>

	{#if selection.active}
		<SelectionBar
			count={selection.count}
			hidden={selection.hiddenCount(rowIds)}
			limit={SELECTION_LIMIT}
			{visibleSelected}
			visibleTotal={rowIds.length}
			ontogglevisible={toggleVisible}
			onclear={() => selection.clear()}
			onexit={() => selection.exit()}
		>
			{#snippet actions({ disabled })}
				<Button variant="outline" {disabled} onclick={removeSelected}>
					<Trash2 />
					Remove
				</Button>
			{/snippet}
		</SelectionBar>
	{/if}

	<ListTable
		label="Connections"
		what="your connections"
		columns={[
			...(selection.active ? [{ label: 'Select' }] : []),
			{ label: 'From' },
			{ label: 'Connection', sortKey: 'type' },
			{ label: 'To' },
			{ label: 'Added', sortKey: 'created_at' },
			{ label: 'Actions', end: true }
		]}
		rows={list.rows}
		rowKey={(edge) => edge.id}
		loading={list.loading}
		failed={list.failed}
		onretry={() => void list.load({ type: typeParam, item: itemParam, text: textParam, sort })}
		{empty}
		{sort}
		onsort={(key) => (sort = nextSort(sort, key as EdgeSort))}
		{list}
		noun="connection"
		skeletonClass="h-20"
	>
		<!-- The table tops its cells; these rows hold pictures, so the text sits level with them. -->
		{#snippet row(edge)}
			<Table.Row>
				{#if selection.active}
					<Table.Cell class="align-middle!">{@render pick(edge)}</Table.Cell>
				{/if}
				<Table.Cell class="align-middle!">{@render end(edge.source_id)}</Table.Cell>
				<Table.Cell class="align-middle!">{@render connection(edge)}</Table.Cell>
				<Table.Cell class="align-middle!">{@render end(edge.target_id)}</Table.Cell>
				<Table.Cell class="align-middle! text-muted-foreground">
					{formatRelativeTime(edge.created_at)}
				</Table.Cell>
				<Table.Cell class="text-right align-middle!">{@render actions(edge)}</Table.Cell>
			</Table.Row>
		{/snippet}
		{#snippet card(edge)}
			<Card.Root>
				<Card.Content class="space-y-3 p-4">
					{#if selection.active}{@render pick(edge)}{/if}
					{@render end(edge.source_id)}
					<div class="border-l-2 pl-3 text-sm">{@render connection(edge)}</div>
					{@render end(edge.target_id)}
					<div class="flex justify-end">{@render actions(edge)}</div>
				</Card.Content>
			</Card.Root>
		{/snippet}
	</ListTable>
</Page>

<EditConnectionDialog
	edge={editing}
	schema={editingType?.attributes_schema as AttributesSchema | null}
	heading={editHeading}
	returnFocusTo={editTrigger}
	onsaved={(saved) => {
		list.rows = list.rows.map((row) => (row.id === saved.id ? saved : row));
		editing = null;
	}}
	onclose={() => (editing = null)}
/>

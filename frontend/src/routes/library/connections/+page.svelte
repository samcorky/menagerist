<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import BackButton from '$lib/components/back-button.svelte';
	import ListTable from '$lib/components/list-table.svelte';
	import { SvelteURL } from 'svelte/reactivity';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ArrowDown, X } from '@lucide/svelte';
	import {
		getNode,
		listEdges,
		listNodes,
		type EdgeResponse,
		type EdgeSort,
		type EdgeTypeResponse,
		type NodeResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { fetchAllEdgeTypes } from '$lib/edge-types';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { typeLook } from '$lib/item-type-look';
	import { showsSourcePicture } from '$lib/type-inheritance';
	import NodeCover from '$lib/components/node-cover.svelte';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { formatRelativeTime } from '$lib/format-date';
	import { nextSort, sortQuery, type TableSort } from '$lib/table-sort';
	import { PagedList } from '$lib/paged-list.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';
	import * as Table from '$lib/components/ui/table/index.js';

	// Every connection as a row: "Roald Dahl · Written by · Matilda". It is the same
	// connections an item shows, listed together so they can be narrowed to one type or one item.
	const PAGE_SIZE = 50;

	const typeParam = $derived(page.url.searchParams.get('type') ?? '');
	const itemParam = $derived(page.url.searchParams.get('item') ?? '');

	let sort = $state<TableSort<EdgeSort> | null>(null);
	let types = $state<EdgeTypeResponse[]>([]);
	const typeLabels = $derived(new Map(types.map((type) => [type.slug, type.label])));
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
		{ type: string; item: string; sort: TableSort<EdgeSort> | null }
	>(
		async ({ after, params }) => {
			const result = await listEdges({
				query: {
					after,
					limit: PAGE_SIZE,
					...(params.type && { type: params.type }),
					...(params.item && { node_id: params.item }),
					...sortQuery(params.sort)
				}
			});
			if (result.data) void readNames(result.data);
			return result;
		},
		{ mode: 'page' }
	);

	$effect(() => {
		const params = { type: typeParam, item: itemParam, sort };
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

	function narrow(key: 'type' | 'item', value: string) {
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
		typeParam || itemParam
			? 'No connections match.'
			: 'No connections yet. Connect one item to another from its page.'
	);
</script>

<svelte:head>
	<title>Connections - Menagerist</title>
</svelte:head>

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
		{#if itemParam}
			<Button variant="outline" onclick={() => narrow('item', '')}>
				Connections of {itemName || 'this item'}
				<X class="size-4" aria-hidden="true" />
				<span class="sr-only">Show every item's</span>
			</Button>
		{/if}
	</div>

	<ListTable
		label="Connections"
		what="your connections"
		columns={[
			{ label: 'From' },
			{ label: 'Connection', sortKey: 'type' },
			{ label: 'To' },
			{ label: 'Added', sortKey: 'created_at' }
		]}
		rows={list.rows}
		rowKey={(edge) => edge.id}
		loading={list.loading}
		failed={list.failed}
		onretry={() => void list.load({ type: typeParam, item: itemParam, sort })}
		{empty}
		{sort}
		onsort={(key) => (sort = nextSort(sort, key as EdgeSort))}
		{list}
		noun="connection"
		skeletonClass="h-20"
	>
		{#snippet row(edge)}
			<Table.Row>
				<Table.Cell>{@render end(edge.source_id)}</Table.Cell>
				<Table.Cell>{typeLabels.get(edge.type) ?? edge.type}</Table.Cell>
				<Table.Cell>{@render end(edge.target_id)}</Table.Cell>
				<Table.Cell class="text-muted-foreground">{formatRelativeTime(edge.created_at)}</Table.Cell>
			</Table.Row>
		{/snippet}
		{#snippet card(edge)}
			<div class="space-y-2 p-4">
				{@render end(edge.source_id)}
				<p class="flex items-center gap-2 pl-1 text-sm text-muted-foreground">
					<ArrowDown class="size-4" aria-hidden="true" />
					{typeLabels.get(edge.type) ?? edge.type}
				</p>
				{@render end(edge.target_id)}
			</div>
		{/snippet}
	</ListTable>
</Page>

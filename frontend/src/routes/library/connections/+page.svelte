<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import BackButton from '$lib/components/back-button.svelte';
	import ListTable from '$lib/components/list-table.svelte';
	import { SvelteURL } from 'svelte/reactivity';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { X } from '@lucide/svelte';
	import {
		getNode,
		listEdges,
		listNodes,
		type EdgeResponse,
		type EdgeSort,
		type EdgeTypeResponse
	} from '$lib/api/client';
	import { fetchAllEdgeTypes } from '$lib/edge-types';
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

	// The names of the items at the ends of the rows shown, read for each page.
	let names = $state<Record<string, string>>({});
	async function readNames(rows: readonly EdgeResponse[]) {
		const wanted = [...new Set(rows.flatMap((row) => [row.source_id, row.target_id]))].filter(
			(id) => !(id in names)
		);
		if (wanted.length === 0) return;
		const found = await listNodes({ query: { id: wanted, limit: wanted.length } });
		const next = { ...names };
		for (const node of found.data ?? []) next[node.id] = node.name;
		names = next;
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

	const name = (id: string) => names[id] ?? '…';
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
	<a
		href={resolve('/items/[id]', { id })}
		class="rounded-sm underline decoration-muted-foreground decoration-dotted underline-offset-4 outline-none hover:decoration-solid focus-visible:ring-2 focus-visible:ring-ring"
	>
		{name(id)}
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
			<div class="space-y-1 p-4">
				<p class="font-medium">{@render end(edge.source_id)}</p>
				<p class="text-sm text-muted-foreground">{typeLabels.get(edge.type) ?? edge.type}</p>
				<p class="font-medium">{@render end(edge.target_id)}</p>
			</div>
		{/snippet}
	</ListTable>
</Page>

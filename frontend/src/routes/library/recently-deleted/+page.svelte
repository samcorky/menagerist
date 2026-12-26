<script lang="ts">
	import Page from '$lib/components/page.svelte';
	import { tick, untrack } from 'svelte';
	import { nextSort, sortQuery, type TableSort } from '$lib/table-sort';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import { RotateCcw, Trash2 } from '@lucide/svelte';
	import {
		listDeletedCollections,
		listDeletedEdges,
		listDeletedNodes,
		listDeletedViews,
		purgeCollection,
		purgeEdge,
		purgeNode,
		purgeView,
		restoreCollection,
		restoreEdge,
		restoreNode,
		restoreView,
		type DeletedNodeSort
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { auth } from '$lib/auth.svelte.js';
	import { fetchAllEdgeTypes } from '$lib/edge-types';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import {
		NOTHING_DELETED_MESSAGE,
		DELETED_PAGE_SIZE,
		connectionBlocked,
		deletedCollectionBadge,
		deletedConnectionName,
		deletedItemType,
		describeDeleted,
		nextCursor,
		purgeDescription,
		deletedActionError,
		type DeletedTab
	} from '$lib/recently-deleted';
	import { VIEW_KIND_LABELS } from '$lib/saved-views';
	import { formatDateTime } from '$lib/format-date';
	import BackButton from '$lib/components/back-button.svelte';
	import ListTable from '$lib/components/list-table.svelte';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import * as Table from '$lib/components/ui/table/index.js';

	type Row = {
		id: string;
		name: string;
		deletedAt: string;
		type?: string | null;
		badge?: 'Smart' | 'Connections' | 'List';
		/** Why a removed connection cannot be restored yet. */
		blocked?: string | null;
	};
	type Pane = {
		rows: Row[];
		total: number | null;
		cursor: string | null;
		loading: boolean;
		loadingMore: boolean;
		error: string | null;
	};

	const emptyPane = (): Pane => ({
		rows: [],
		total: null,
		cursor: null,
		loading: true,
		loadingMore: false,
		error: null
	});

	let tab = $state<DeletedTab>('items');
	let panes = $state<Record<DeletedTab, Pane>>({
		items: emptyPane(),
		collections: emptyPane(),
		connections: emptyPane(),
		views: emptyPane()
	});
	let typeLabels = $state<Record<string, string>>({});
	let connectionLabels = $state<Record<string, string>>({});
	let now = $state(new Date());
	let busyId = $state<string | null>(null);
	let actionError = $state<{ id: string; message: string } | null>(null);
	let purgeTarget = $state<{ tab: DeletedTab; row: Row } | null>(null);
	let listEl = $state<HTMLElement>();
	// One sort serves every tab; connections have no name of their own, so ignore that key.
	// The server sorts, so the lists are read again from the first page when it changes.
	let sort = $state<TableSort<DeletedNodeSort> | null>(null);

	const pane = $derived(panes[tab]);
	const noun = $derived(tab === 'views' ? 'saved views' : tab);
	const labels = $derived(
		tab === 'connections' ? connectionLabels : tab === 'views' ? VIEW_KIND_LABELS : typeLabels
	);
	const canRestore = $derived(
		auth.can(
			tab === 'collections'
				? 'collections:collection:write'
				: tab === 'views'
					? 'views:view:write'
					: 'graph:item:write'
		)
	);
	const canPurge = $derived(
		auth.can(
			tab === 'collections'
				? 'collections:collection:purge'
				: tab === 'views'
					? 'views:view:purge'
					: 'graph:item:purge'
		)
	);

	async function fetchPage(which: DeletedTab, after: string | null) {
		const query = { limit: DELETED_PAGE_SIZE, ...(after ? { after } : {}), ...sortQuery(sort) };
		if (which === 'connections') {
			// Connections have no name to sort by; the server's default is newest first.
			const by =
				sort?.key === 'deleted_at' ? { sort: ['deleted_at' as const], order: [sort.order] } : {};
			const result = await listDeletedEdges({
				query: { limit: DELETED_PAGE_SIZE, ...(after ? { after } : {}), ...by }
			});
			if (result.error || !result.data) return { error: networkAwareError(result).title };
			const rows: Row[] = result.data.map((r) => ({
				id: r.id,
				name: deletedConnectionName(r),
				deletedAt: r.deleted_at,
				type: r.type,
				blocked: connectionBlocked(r)
			}));
			return { rows, ids: result.data, response: result.response };
		}
		if (which === 'items') {
			const result = await listDeletedNodes({ query });
			if (result.error || !result.data) return { error: networkAwareError(result).title };
			const rows: Row[] = result.data.map((r) => ({
				id: r.id,
				name: r.name,
				deletedAt: r.deleted_at,
				type: r.type
			}));
			return { rows, ids: result.data, response: result.response };
		}
		if (which === 'views') {
			const result = await listDeletedViews({ query });
			if (result.error || !result.data) return { error: networkAwareError(result).title };
			const rows: Row[] = result.data.map((r) => ({
				id: r.id,
				name: r.name,
				deletedAt: r.deleted_at,
				type: r.kind
			}));
			return { rows, ids: result.data, response: result.response };
		}
		const result = await listDeletedCollections({ query });
		if (result.error || !result.data) return { error: networkAwareError(result).title };
		const rows: Row[] = result.data.map((r) => ({
			id: r.id,
			name: r.name,
			deletedAt: r.deleted_at,
			badge: deletedCollectionBadge(r.kind)
		}));
		return { rows, ids: result.data, response: result.response };
	}

	async function load(which: DeletedTab, more = false) {
		const current = panes[which];
		if (more ? current.loadingMore : false) return;
		if (more) current.loadingMore = true;
		else {
			// The rows stay, dimmed, until the first page comes back, so a new sort does not jump.
			current.loading = true;
		}
		current.error = null;
		try {
			const page = await fetchPage(which, more ? current.cursor : null);
			if ('error' in page) current.error = page.error ?? 'Something went wrong.';
			else {
				current.rows = more ? [...current.rows, ...page.rows] : page.rows;
				const total = Number(page.response?.headers.get('total-count'));
				current.total =
					Number.isFinite(total) && page.response?.headers.has('total-count') ? total : null;
				current.cursor = nextCursor(page.response?.headers.get('link'));
			}
		} catch {
			current.error = 'Could not load the list. Check your connection and try again.';
		}
		now = new Date();
		current.loading = false;
		current.loadingMore = false;
	}

	$effect(() => {
		void sort;
		// Only the sort re-runs this; the loads read and write the panes themselves.
		untrack(() => {
			void load('items');
			void load('collections');
			void load('connections');
			void load('views');
		});
	});

	$effect(() => {
		void fetchAllNodeTypes().then((types) => {
			if (types) typeLabels = Object.fromEntries(types.map((t) => [t.slug, t.label]));
		});
		void fetchAllEdgeTypes().then((types) => {
			if (types) connectionLabels = Object.fromEntries(types.map((t) => [t.slug, t.label]));
		});
	});

	const calls = {
		items: {
			restore: (id: string) => restoreNode({ path: { node_id: id } }),
			purge: (id: string) => purgeNode({ path: { node_id: id } })
		},
		collections: {
			restore: (id: string) => restoreCollection({ path: { collection_id: id } }),
			purge: (id: string) => purgeCollection({ path: { collection_id: id } })
		},
		connections: {
			restore: (id: string) => restoreEdge({ path: { edge_id: id } }),
			purge: (id: string) => purgeEdge({ path: { edge_id: id } })
		},
		views: {
			restore: (id: string) => restoreView({ path: { view_id: id } }),
			purge: (id: string) => purgeView({ path: { view_id: id } })
		}
	};

	async function removeRow(which: DeletedTab, id: string) {
		const target = panes[which];
		target.rows = target.rows.filter((r) => r.id !== id);
		if (target.total !== null) target.total = Math.max(0, target.total - 1);
		await tick();
		listEl?.focus();
	}

	async function handleRestore(row: Row) {
		if (busyId) return;
		busyId = row.id;
		actionError = null;
		const which = tab;
		try {
			const result = await calls[which].restore(row.id);
			if (result.error) {
				actionError = {
					id: row.id,
					message: deletedActionError(
						'restore',
						result.response?.status,
						errorMessage(result.error)
					)
				};
			} else {
				await removeRow(which, row.id);
				toast.success(`${row.name} restored`);
				// Restoring an item frees the connections that were waiting for it.
				if (which === 'items') void load('connections');
			}
		} catch {
			actionError = { id: row.id, message: deletedActionError('restore', undefined, '') };
		} finally {
			busyId = null;
		}
	}

	async function handlePurge() {
		if (!purgeTarget || busyId) return;
		const { tab: which, row } = purgeTarget;
		busyId = row.id;
		actionError = null;
		try {
			const result = await calls[which].purge(row.id);
			if (result.error) {
				actionError = {
					id: row.id,
					message: deletedActionError('purge', result.response?.status, errorMessage(result.error))
				};
			} else {
				await removeRow(which, row.id);
				toast.success(`${row.name} permanently deleted`);
				// Purging an item takes its connections with it.
				if (which === 'items') void load('connections');
			}
		} catch {
			actionError = { id: row.id, message: deletedActionError('purge', undefined, '') };
		} finally {
			purgeTarget = null;
			busyId = null;
		}
	}

	const tabs: { id: DeletedTab; label: string }[] = [
		{ id: 'items', label: 'Items' },
		{ id: 'collections', label: 'Collections' },
		{ id: 'connections', label: 'Connections' },
		{ id: 'views', label: 'Saved views' }
	];
</script>

<svelte:head>
	<title>Recently deleted - Menagerist</title>
</svelte:head>

{#snippet collectionBadge(row: Row)}
	{#if row.badge === 'Smart'}
		<Badge variant="secondary" class="shrink-0">Smart</Badge>
	{:else if row.badge === 'List'}
		<Badge variant="outline" class="shrink-0">List</Badge>
	{/if}
{/snippet}

{#snippet rowActions(row: Row, compact: boolean)}
	{#if canRestore}
		<Button
			type="button"
			variant="outline"
			class={compact ? 'h-9' : 'flex-1 sm:flex-none pointer-coarse:h-11'}
			disabled={busyId !== null || Boolean(row.blocked)}
			aria-label="Restore {row.name}"
			onclick={() => void handleRestore(row)}
		>
			{#if busyId === row.id && purgeTarget === null}
				<Spinner class="size-4" />
			{:else}
				<RotateCcw class="size-4" aria-hidden="true" />
			{/if}
			Restore
		</Button>
	{/if}
	{#if canPurge}
		<Button
			type="button"
			variant="outline"
			class={compact ? 'h-9' : 'flex-1 sm:flex-none pointer-coarse:h-11'}
			disabled={busyId !== null}
			aria-label="Purge {row.name}"
			onclick={() => (purgeTarget = { tab, row })}
		>
			<Trash2 class="size-4" aria-hidden="true" />
			Purge
		</Button>
	{/if}
{/snippet}

<Page width="fluid">
	<BackButton peer fallback={resolve('/settings')} />
	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">Recently deleted</h1>
		<p class="mt-1 text-muted-foreground">Restore something you deleted, or delete it for good.</p>
	</div>

	<div class="flex flex-wrap gap-2" role="group" aria-label="Show">
		{#each tabs as t (t.id)}
			<Button
				type="button"
				variant={tab === t.id ? 'secondary' : 'outline'}
				class="flex-1 sm:flex-none pointer-coarse:h-11"
				aria-pressed={tab === t.id}
				onclick={() => {
					tab = t.id;
					actionError = null;
				}}
			>
				{t.label}
				{#if panes[t.id].total !== null}
					<span class="text-muted-foreground">({panes[t.id].total})</span>
				{/if}
			</Button>
		{/each}
	</div>

	<div class="outline-none" bind:this={listEl} tabindex="-1">
		<ListTable
			label="Deleted {noun}"
			what="the deleted {noun}"
			columns={[
				tab === 'connections' ? { label: 'Between' } : { label: 'Name', sortKey: 'name' },
				...(tab === 'items' || tab === 'views' ? [{ label: 'Type' }] : []),
				...(tab === 'connections' ? [{ label: 'Connection' }] : []),
				{ label: 'When', sortKey: 'deleted_at' },
				...(canRestore || canPurge ? [{ label: 'Actions', end: true }] : [])
			]}
			rows={pane.rows}
			rowKey={(row) => row.id}
			loading={pane.loading}
			failed={pane.error !== null}
			onretry={() => void load(tab)}
			empty={NOTHING_DELETED_MESSAGE}
			{sort}
			onsort={(key) => (sort = nextSort(sort, key as DeletedNodeSort))}
		>
			{#snippet row(row)}
				<Table.Row>
					<Table.Cell class="max-w-sm">
						<div class="flex items-center gap-2">
							<p class="truncate font-medium" title={row.name}>{row.name}</p>
							{@render collectionBadge(row)}
						</div>
						{#if row.blocked}
							<p class="mt-1 text-sm text-muted-foreground">{row.blocked}</p>
						{/if}
						{#if actionError?.id === row.id}
							<p class="mt-1 text-sm text-destructive" role="alert">{actionError.message}</p>
						{/if}
					</Table.Cell>
					{#if tab !== 'collections'}
						<Table.Cell class="text-muted-foreground">
							{deletedItemType(row.type, labels) ?? '—'}
						</Table.Cell>
					{/if}
					<Table.Cell class="text-muted-foreground">
						<time datetime={row.deletedAt} title={formatDateTime(row.deletedAt).local}>
							{describeDeleted(row.deletedAt, now)}
						</time>
					</Table.Cell>
					{#if canRestore || canPurge}
						<Table.Cell>
							<div class="flex justify-end gap-2">
								{@render rowActions(row, true)}
							</div>
						</Table.Cell>
					{/if}
				</Table.Row>
			{/snippet}
			{#snippet card(row)}
				{const type = $derived(deletedItemType(row.type, labels))}
				<Card.Root>
					<Card.Content
						class="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
					>
						<div class="min-w-0 space-y-1">
							<div class="flex items-center gap-2">
								<p class="font-medium break-words">{row.name}</p>
								{@render collectionBadge(row)}
							</div>
							<p class="text-xs text-muted-foreground">
								{#if type}{type} &middot;{/if}
								{describeDeleted(row.deletedAt, now)}
							</p>
							{#if row.blocked}
								<p class="text-sm text-muted-foreground">{row.blocked}</p>
							{/if}
							{#if actionError?.id === row.id}
								<p class="text-sm text-destructive" role="alert">{actionError.message}</p>
							{/if}
						</div>
						{#if canRestore || canPurge}
							<div class="flex shrink-0 gap-2">
								{@render rowActions(row, false)}
							</div>
						{/if}
					</Card.Content>
				</Card.Root>
			{/snippet}
		</ListTable>
	</div>
	{#if pane.cursor && !pane.error}
		<Button
			type="button"
			variant="outline"
			class="w-fit pointer-coarse:h-11"
			disabled={pane.loadingMore}
			onclick={() => void load(tab, true)}
		>
			{#if pane.loadingMore}<Spinner class="size-4" />{/if}
			Load more
		</Button>
	{/if}
</Page>

<ConfirmDialog
	open={purgeTarget !== null}
	title="Delete for good?"
	description={purgeTarget ? purgeDescription(purgeTarget.row.name) : ''}
	confirmLabel="Purge"
	busyLabel="Deleting…"
	busy={busyId !== null && purgeTarget !== null}
	onOpenChange={(open) => {
		if (!open && busyId === null) purgeTarget = null;
	}}
	onConfirm={() => void handlePurge()}
/>

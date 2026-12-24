<script lang="ts">
	import { ChevronDown } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		getNode,
		listNodeHistory,
		undoBulkRun,
		undoItemChange,
		type HistoryEntryResponse
	} from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import HistoryEntries from '$lib/components/history-entries.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import {
		describeEntry,
		linkUndoSummary,
		otherItem,
		undoRunSummary,
		undoSummary,
		type Reversal
	} from '$lib/item-history';
	import { nextCursor } from '$lib/paging';
	import type { JsonSchemaProperty } from '$lib/schema-types';

	// What has happened to an item and its connections, newest first. Nothing is read until the
	// person opens it, so an item page costs no more for having a long history.
	let {
		nodeId,
		refreshKey,
		fieldLabel,
		fieldProp,
		relationshipLabel,
		onchanged
	}: {
		nodeId: string;
		/** Changes whenever the item or its connections do, to read the history again. */
		refreshKey: string;
		fieldLabel: (key: string) => string;
		fieldProp: (key: string) => JsonSchemaProperty | undefined;
		relationshipLabel: (slug: string, outgoing: boolean) => string;
		/** Called after an undo has changed the item, so the page can read it again. */
		onchanged?: () => void;
	} = $props();

	const PAGE = 20;

	let open = $state(false);
	let entries = $state.raw<HistoryEntryResponse[]>([]);
	let after = $state<string | null>(null);
	let loading = $state(false);
	let failed = $state(false);
	let names = $state.raw<ReadonlyMap<string, string>>(new Map());
	// Only the latest read may land.
	let requestId = 0;

	$effect(() => {
		void refreshKey;
		const id = nodeId;
		if (open) void load(id, null);
	});

	async function load(id: string, cursor: string | null) {
		const mine = ++requestId;
		loading = true;
		failed = false;
		const result = await listNodeHistory({
			path: { node_id: id },
			query: { limit: PAGE, ...(cursor ? { after: cursor } : {}) }
		});
		if (mine !== requestId) return;
		if (result.error || !result.data) {
			failed = true;
			loading = false;
			return;
		}
		const page = result.data;
		const found = await namesFor(page, id);
		if (mine !== requestId) return;
		names = found;
		entries = cursor ? [...entries, ...page] : page;
		after = nextCursor(result.response?.headers.get('Link'));
		loading = false;
	}

	// The names of the items at the other end of this page's connections; one that has been
	// deleted, or that the person cannot see, is left unnamed.
	async function namesFor(page: HistoryEntryResponse[], id: string) {
		const wanted = page
			.filter((entry) => entry.subject_kind === 'connection')
			.map((entry) => otherItem(entry, id))
			.filter((other): other is string => other !== undefined && !names.has(other));
		const found = await Promise.all(
			[...new Set(wanted)].map(async (other) => {
				const result = await getNode({ path: { node_id: other } });
				return result.data ? ([other, result.data.name] as const) : null;
			})
		);
		return new Map([...names, ...found.filter((pair) => pair !== null)]);
	}

	// An entry that a later one has already put back offers no undo; newer entries are loaded
	// before older ones, so the undo is on the page whenever it exists.
	const undone = $derived(
		new Set(entries.flatMap((entry) => (entry.undoes ? [entry.undoes] : [])))
	);
	const canUndo = (entry: HistoryEntryResponse) =>
		!undone.has(entry.id) &&
		((entry.subject_kind === 'item' && entry.action === 'updated') ||
			entry.subject_kind === 'connection' ||
			entry.subject_kind === 'media' ||
			entry.subject_kind === 'enrichment_link');

	// A bulk action, an applied fill run or a review applied by hand can be undone as a whole
	// from any entry of it that has not been put back. A run can reach other items, so it is
	// always offered; a review is all on this item, so it is offered only when it made more
	// than one entry, as one entry alone is undone by its own button.
	const groupOf = (entry: HistoryEntryResponse) => entry.run_id ?? entry.group_id ?? null;
	const sharesGroup = (entry: HistoryEntryResponse) =>
		entry.run_id !== null ||
		entries.filter((other) => other.group_id === entry.group_id).length > 1;
	const canUndoRun = (entry: HistoryEntryResponse) =>
		(entry.cause === 'bulk' || entry.cause === 'enrichment') &&
		groupOf(entry) !== null &&
		sharesGroup(entry) &&
		canUndo(entry);

	async function undoRun(entry: HistoryEntryResponse) {
		const group = groupOf(entry);
		if (!group) return;
		const result = await undoBulkRun({ path: { bulk_run_id: group } });
		if (result.error || !result.data) {
			toast.error("Couldn't undo that bulk action");
			return;
		}
		const { title, description } = undoRunSummary(result.data.items);
		toast.success(title, { description });
		await load(nodeId, null);
		onchanged?.();
	}

	const reversal = (entry: HistoryEntryResponse): Reversal => {
		const added = entry.action === 'added';
		if (entry.subject_kind === 'media') return added ? 'file_taken_off' : 'file_put_back';
		if (entry.subject_kind === 'enrichment_link') return added ? 'link_taken_off' : 'link_put_back';
		return added ? 'taken_away' : 'brought_back';
	};

	async function undo(entry: HistoryEntryResponse) {
		const result = await undoItemChange({
			path: { node_id: nodeId, history_entry_id: entry.id },
			body: {}
		});
		if (result.error || !result.data) {
			toast.error("Couldn't undo that change");
			return;
		}
		const { title, description } =
			entry.subject_kind === 'enrichment_link' && !result.data.reversed
				? linkUndoSummary(result.data.restored, result.data.skipped)
				: undoSummary(
						result.data.restored,
						result.data.skipped,
						fieldLabel,
						result.data.reversed ? reversal(entry) : null
					);
		if (result.data.restored.length > 0 || result.data.reversed)
			toast.success(title, { description });
		else toast.info(title, { description });
		await load(nodeId, null);
		onchanged?.();
	}

	const told = $derived(
		entries.map((entry) => ({
			entry,
			...describeEntry(entry, {
				me: auth.user?.id ?? null,
				itemId: nodeId,
				fieldLabel,
				fieldProp,
				relationshipLabel,
				itemName: (id) => names.get(id)
			})
		}))
	);
</script>

<Card.Root data-testid="item-history">
	<Card.Header class="flex flex-row items-center justify-between gap-2">
		<Card.Title class="font-heading">History</Card.Title>
		<Button
			type="button"
			variant="ghost"
			size="sm"
			aria-expanded={open}
			onclick={() => (open = !open)}
		>
			{open ? 'Hide' : 'Show'}
			<ChevronDown class="size-4 {open ? 'rotate-180' : ''}" aria-hidden="true" />
		</Button>
	</Card.Header>
	{#if open}
		<Card.Content class="space-y-3">
			{#if failed}
				<LoadFailed what="the history" compact onretry={() => void load(nodeId, null)} />
			{:else if told.length === 0}
				<p class="text-sm text-muted-foreground">
					{loading ? 'Reading the history…' : 'Nothing has been recorded for this item yet.'}
				</p>
			{:else}
				<HistoryEntries
					{told}
					hasMore={after !== null}
					{loading}
					onmore={() => void load(nodeId, after)}
					{canUndo}
					onundo={undo}
					{canUndoRun}
					onundorun={undoRun}
				/>
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

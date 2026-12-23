<script lang="ts">
	import { ChevronDown } from '@lucide/svelte';
	import { getNode, listNodeHistory, type HistoryEntryResponse } from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import HistoryEntries from '$lib/components/history-entries.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { describeEntry, otherItem } from '$lib/item-history';
	import { nextCursor } from '$lib/paging';
	import type { JsonSchemaProperty } from '$lib/schema-types';

	// What has happened to an item and its connections, newest first. Nothing is read until the
	// person opens it, so an item page costs no more for having a long history.
	let {
		nodeId,
		refreshKey,
		fieldLabel,
		fieldProp,
		relationshipLabel
	}: {
		nodeId: string;
		/** Changes whenever the item or its connections do, to read the history again. */
		refreshKey: string;
		fieldLabel: (key: string) => string;
		fieldProp: (key: string) => JsonSchemaProperty | undefined;
		relationshipLabel: (slug: string, outgoing: boolean) => string;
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
				/>
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

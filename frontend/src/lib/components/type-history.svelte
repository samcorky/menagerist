<script lang="ts">
	import { ChevronDown } from '@lucide/svelte';
	import {
		listEdgeTypeHistory,
		listNodeTypeHistory,
		type HistoryEntryResponse
	} from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import HistoryEntries from '$lib/components/history-entries.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { describeTypeEntry } from '$lib/item-history';
	import { nextCursor } from '$lib/paging';

	// What has been changed on an item type or a connection type, newest first. Nothing is read
	// until the person opens it.
	let { kind, typeId }: { kind: 'item' | 'connection'; typeId: string } = $props();

	const PAGE = 20;

	let open = $state(false);
	let entries = $state.raw<HistoryEntryResponse[]>([]);
	let after = $state<string | null>(null);
	let loading = $state(false);
	let failed = $state(false);
	// Only the latest read may land.
	let requestId = 0;

	$effect(() => {
		const id = typeId;
		if (open) void load(id, null);
	});

	async function load(id: string, cursor: string | null) {
		const mine = ++requestId;
		loading = true;
		failed = false;
		const query = { limit: PAGE, ...(cursor ? { after: cursor } : {}) };
		const result =
			kind === 'item'
				? await listNodeTypeHistory({ path: { node_type_id: id }, query })
				: await listEdgeTypeHistory({ path: { edge_type_id: id }, query });
		if (mine !== requestId) return;
		if (result.error || !result.data) {
			failed = true;
			loading = false;
			return;
		}
		entries = cursor ? [...entries, ...result.data] : result.data;
		after = nextCursor(result.response?.headers.get('Link'));
		loading = false;
	}

	const told = $derived(
		entries.map((entry) => ({
			entry,
			...describeTypeEntry(entry, {
				me: auth.user?.id ?? null,
				things: kind === 'item' ? 'items' : 'connections'
			})
		}))
	);
</script>

<Card.Root data-testid="type-history">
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
				<LoadFailed what="the history" compact onretry={() => void load(typeId, null)} />
			{:else if told.length === 0}
				<p class="text-sm text-muted-foreground">
					{loading ? 'Reading the history…' : 'Nothing has been recorded for this type yet.'}
				</p>
			{:else}
				<HistoryEntries
					{told}
					hasMore={after !== null}
					{loading}
					onmore={() => void load(typeId, after)}
				/>
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

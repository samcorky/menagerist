<script lang="ts">
	import { ChevronDown } from '@lucide/svelte';
	import {
		listInstanceSettingsHistory,
		listMySettingsHistory,
		type SettingsHistoryEntryResponse
	} from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import HistoryEntries from '$lib/components/history-entries.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { describeSettingsEntry } from '$lib/item-history';
	import { nextCursor } from '$lib/paging';

	// What has been changed in the server's settings, or in a person's own preferences, newest
	// first. Nothing is read until it is opened; `refreshKey` reads it again after a change.
	let {
		kind,
		title,
		refreshKey = null
	}: { kind: 'instance' | 'mine'; title: (key: string) => string; refreshKey?: unknown } = $props();

	const PAGE = 20;

	let open = $state(false);
	let entries = $state.raw<SettingsHistoryEntryResponse[]>([]);
	let after = $state<string | null>(null);
	let loading = $state(false);
	let failed = $state(false);
	// Only the latest read may land.
	let requestId = 0;

	$effect(() => {
		void refreshKey;
		if (open) void load(null);
	});

	async function load(cursor: string | null) {
		const mine = ++requestId;
		loading = true;
		failed = false;
		const query = { limit: PAGE, ...(cursor ? { after: cursor } : {}) };
		const result =
			kind === 'instance'
				? await listInstanceSettingsHistory({ query })
				: await listMySettingsHistory({ query });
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
			...describeSettingsEntry(entry, { me: auth.user?.id ?? null, title })
		}))
	);
</script>

<Card.Root data-testid="settings-history">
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
				<LoadFailed what="the history" compact onretry={() => void load(null)} />
			{:else if told.length === 0}
				<p class="text-sm text-muted-foreground">
					{loading ? 'Reading the history…' : 'Nothing has been changed yet.'}
				</p>
			{:else}
				<HistoryEntries {told} hasMore={after !== null} {loading} onmore={() => void load(after)} />
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

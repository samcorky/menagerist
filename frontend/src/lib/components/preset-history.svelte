<script lang="ts">
	import { ChevronDown } from '@lucide/svelte';
	import {
		listPresetHistory,
		undoPresetChange,
		type PresetHistoryEntryResponse
	} from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import HistoryEntries from '$lib/components/history-entries.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { PRESET_UNDO_NAMES, describePresetEntry, undoSummary } from '$lib/item-history';
	import { toast } from 'svelte-sonner';
	import { nextCursor } from '$lib/paging';

	// What has been changed on a saved field, group or list, newest first. Nothing is read until the person opens it.
	let { presetId, onchanged }: { presetId: string; onchanged?: () => void } = $props();

	const PAGE = 20;

	let open = $state(false);
	let entries = $state.raw<PresetHistoryEntryResponse[]>([]);
	let after = $state<string | null>(null);
	let loading = $state(false);
	let failed = $state(false);
	// Only the latest read may land.
	let requestId = 0;

	$effect(() => {
		const id = presetId;
		if (open) void load(id, null);
	});

	async function load(id: string, cursor: string | null) {
		const mine = ++requestId;
		loading = true;
		failed = false;
		const result = await listPresetHistory({
			path: { preset_id: id },
			query: { limit: PAGE, ...(cursor ? { after: cursor } : {}) }
		});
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

	// An entry that a later one has already put back offers no undo.
	const undone = $derived(
		new Set(entries.flatMap((entry) => (entry.undoes ? [entry.undoes] : [])))
	);
	const canUndo = (entry: PresetHistoryEntryResponse) =>
		entry.action === 'updated' && !undone.has(entry.id);

	async function undo(entry: PresetHistoryEntryResponse) {
		const result = await undoPresetChange({
			path: { preset_id: presetId, history_entry_id: entry.id },
			body: {}
		});
		if (result.error || !result.data) {
			toast.error("Couldn't undo that change");
			return;
		}
		const { title, description } = undoSummary(
			result.data.restored,
			result.data.skipped,
			(key) => key,
			null,
			PRESET_UNDO_NAMES
		);
		if (result.data.restored.length > 0) toast.success(title, { description });
		else toast.info(title, { description });
		await load(presetId, null);
		// The form holds the list as it was opened, so it is closed rather than left to be
		// saved over what was just put back.
		onchanged?.();
	}

	const told = $derived(
		entries.map((entry) => ({
			entry,
			...describePresetEntry(entry, { me: auth.user?.id ?? null })
		}))
	);
</script>

<Card.Root data-testid="preset-history">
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
				<LoadFailed what="the history" compact onretry={() => void load(presetId, null)} />
			{:else if told.length === 0}
				<p class="text-sm text-muted-foreground">
					{loading ? 'Reading the history…' : 'Nothing has been recorded for this yet.'}
				</p>
			{:else}
				<HistoryEntries
					{told}
					hasMore={after !== null}
					{loading}
					onmore={() => void load(presetId, after)}
					{canUndo}
					onundo={undo}
				/>
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

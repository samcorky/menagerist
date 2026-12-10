<script lang="ts">
	import { ChevronDown, ArrowRight } from '@lucide/svelte';
	import { getNode, listNodeHistory, type HistoryEntryResponse } from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import HistoryValue from '$lib/components/history-value.svelte';
	import LoadFailed from '$lib/components/load-failed.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import { formatDateTime, formatRelativeTime } from '$lib/format-date';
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
				<ol class="divide-y">
					{#each told as { entry, title, by, rows } (entry.id)}
						<li class="space-y-1 py-2 first:pt-0 last:pb-0">
							<p class="text-sm font-medium break-words">{title}</p>
							<p class="text-xs text-muted-foreground">
								{by} ·
								<time datetime={entry.created_at} title={formatDateTime(entry.created_at).local}>
									{formatRelativeTime(entry.created_at)}
								</time>
							</p>
							{#if rows.length > 0}
								<dl class="space-y-0.5 text-xs">
									{#each rows as row (row.label)}
										<div class="flex flex-wrap gap-x-1.5">
											<dt class="text-muted-foreground">{row.label}:</dt>
											<dd class="min-w-0 break-words">
												{#if row.notes}
													{#each row.notes as note (note)}
														<span class="block">{note}</span>
													{/each}
												{:else if row.was !== null && row.now !== null}
													<span class="line-through decoration-muted-foreground opacity-60">
														<HistoryValue text={row.was} value={row.oldValue} prop={row.prop} />
													</span>
													<span class="sr-only">changed to</span>
													<ArrowRight class="inline size-3.5 align-[-2px]" aria-hidden="true" />
													<HistoryValue text={row.now} value={row.newValue} prop={row.prop} />
												{:else if row.now !== null}
													<HistoryValue text={row.now} value={row.newValue} prop={row.prop} />
													<span class="text-muted-foreground">(added)</span>
												{:else if row.was !== null}
													<span class="line-through decoration-muted-foreground opacity-60">
														<HistoryValue text={row.was} value={row.oldValue} prop={row.prop} />
													</span>
													<span class="text-muted-foreground">(removed)</span>
												{:else}
													changed
												{/if}
											</dd>
										</div>
									{/each}
								</dl>
							{/if}
						</li>
					{/each}
				</ol>
				{#if after}
					<Button
						type="button"
						variant="outline"
						size="sm"
						disabled={loading}
						onclick={() => void load(nodeId, after)}
					>
						{loading ? 'Reading…' : 'Show older'}
					</Button>
				{/if}
			{/if}
		</Card.Content>
	{/if}
</Card.Root>

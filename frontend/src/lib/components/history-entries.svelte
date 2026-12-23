<script lang="ts">
	import { ArrowRight } from '@lucide/svelte';
	import type { HistoryEntryResponse } from '$lib/api/client';
	import HistoryValue from '$lib/components/history-value.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { formatDateTime, formatRelativeTime } from '$lib/format-date';
	import type { ToldEntry } from '$lib/item-history';

	// The entries of a history as a list, with a button for the older ones: shared by an item's
	// history and a type's.
	let {
		told,
		hasMore,
		loading,
		onmore
	}: {
		told: (ToldEntry & { entry: HistoryEntryResponse })[];
		hasMore: boolean;
		loading: boolean;
		onmore: () => void;
	} = $props();
</script>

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
{#if hasMore}
	<Button type="button" variant="outline" size="sm" disabled={loading} onclick={onmore}>
		{loading ? 'Reading…' : 'Show older'}
	</Button>
{/if}

<script lang="ts">
	import { formatDateTime } from '$lib/format-date';
	import { enrichmentSources } from '$lib/enrichment-sources.svelte';
	import type { MadeLink } from '$lib/enrichment-runs';
	import ItemNameLink from '$lib/components/item-name-link.svelte';
	import ListTable from '$lib/components/list-table.svelte';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Table from '$lib/components/ui/table/index.js';

	// What a run linked: a table on desktop and cards on a phone, an item and what it was matched
	// to, with when. After an undo they stay, marked removed, so what the run did can still be read.
	let {
		links,
		removed = false
	}: {
		links: readonly MadeLink[];
		/** The run has been undone, so these links are no longer there. */
		removed?: boolean;
	} = $props();

	const SHOWN = 25;
	let shown = $state(SHOWN);

	const label = (key: string) =>
		enrichmentSources.providers.find((source) => source.key === key)?.label ?? key;
</script>

{#snippet when(link: MadeLink)}
	{#if link.madeAt}
		{const stamp = $derived(formatDateTime(link.madeAt, { seconds: true }))}
		<time datetime={link.madeAt} title={stamp.utc}>{stamp.local}</time>
	{:else}
		<span aria-label="Not recorded">–</span>
	{/if}
{/snippet}

<section aria-label="Linked" data-testid="run-linked" class="flex flex-col gap-2">
	<h2 class="font-medium">
		Linked <span class="font-normal text-muted-foreground">({links.length})</span>
		{#if removed}
			<Badge variant="outline" class="ml-1 align-middle">Removed</Badge>
		{/if}
	</h2>
	<ListTable
		label="Links made"
		what="the links"
		onretry={() => {}}
		loading={false}
		empty="Nothing was linked."
		columns={[{ label: 'Item' }, { label: 'Source' }, { label: 'Matched to' }, { label: 'When' }]}
		rows={links.slice(0, shown)}
		rowKey={(link) => link.key}
	>
		{#snippet row(link)}
			<Table.Row class={removed ? 'text-muted-foreground' : ''}>
				<Table.Head scope="row" class="h-auto px-4 py-2 align-top whitespace-normal">
					<ItemNameLink itemId={link.itemId} />
				</Table.Head>
				<Table.Cell>{label(link.provider)}</Table.Cell>
				<Table.Cell>
					<div class="break-words">{link.title}</div>
					<div class="text-xs text-muted-foreground">{link.externalId}</div>
					{#if link.because}
						<div class="text-xs text-muted-foreground">Linked because {link.because}</div>
					{/if}
				</Table.Cell>
				<Table.Cell class="whitespace-nowrap">{@render when(link)}</Table.Cell>
			</Table.Row>
		{/snippet}
		{#snippet card(link)}
			<div
				class="flex flex-col gap-1 rounded-xl border bg-card px-3 py-3 {removed
					? 'text-muted-foreground'
					: ''}"
			>
				<ItemNameLink itemId={link.itemId} />
				<p class="text-sm break-words">
					{label(link.provider)}: {link.title}
					<span class="text-xs text-muted-foreground">({link.externalId})</span>
				</p>
				{#if link.because}
					<p class="text-xs text-muted-foreground">Linked because {link.because}</p>
				{/if}
				<p class="text-xs text-muted-foreground">{@render when(link)}</p>
			</div>
		{/snippet}
	</ListTable>
	{#if links.length > shown}
		<Button variant="ghost" class="self-start" onclick={() => (shown += SHOWN)}>
			Show more ({links.length - shown})
		</Button>
	{/if}
</section>

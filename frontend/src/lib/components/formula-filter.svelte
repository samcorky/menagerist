<script lang="ts">
	import { Button } from '$lib/components/ui/button/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import QueryBuilder from '$lib/components/query-builder.svelte';
	import { parseQuery } from '$lib/query/codec';
	import { summaryLookup, type Catalogue } from '$lib/query/fields';
	import { describeGroup } from '$lib/query/summary';
	import { emptyQuery } from '$lib/query/tree';
	import type { Query } from '$lib/query/types';

	// The conditions that narrow which connected items a formula counts or reads: the same
	// conditions a smart collection takes, about the item at the far end (never its own
	// connections). `where` is the stored group; none means every connected item.
	let {
		where,
		catalogue,
		label,
		onChange
	}: {
		where: Record<string, unknown> | undefined;
		catalogue: Catalogue;
		label: string;
		onChange: (where: Record<string, unknown> | undefined) => void;
	} = $props();

	let open = $state(false);
	let draft = $state<Query>(emptyQuery());

	let stored = $derived(where ? parseQuery({ v: 1, where }) : null);
	let summary = $derived(
		stored?.where ? describeGroup(stored.where, summaryLookup(catalogue)) : null
	);
	let unreadable = $derived(where !== undefined && stored === null);

	function edit() {
		draft = stored ?? emptyQuery();
		open = true;
	}

	function apply() {
		// A filter with no conditions left is no filter.
		onChange(draft.where ? (draft.where as unknown as Record<string, unknown>) : undefined);
		open = false;
	}
</script>

<div class="flex flex-wrap items-center gap-2">
	<span class="w-28 shrink-0 text-sm text-muted-foreground">{label}</span>
	{#if unreadable}
		<span class="text-sm text-destructive">These conditions can't be shown</span>
	{:else}
		<span class="min-w-0 text-sm {summary ? '' : 'text-muted-foreground'}">
			{summary ?? 'Every connected item'}
		</span>
	{/if}
	<Button type="button" variant="outline" size="sm" onclick={edit}>
		{where ? 'Change' : 'Only some…'}
	</Button>
	{#if where}
		<Button type="button" variant="ghost" size="sm" onclick={() => onChange(undefined)}>
			Use every item
		</Button>
	{/if}
</div>

<ResponsiveDialog.Root bind:open>
	<ResponsiveDialog.Content title="Only count some connected items" size="md" pinned>
		<ResponsiveDialog.Body class="space-y-3 px-1">
			<p class="text-sm text-muted-foreground">
				Items at the other end of the connection count only when they match.
			</p>
			<QueryBuilder
				inline
				scope="linked"
				sortable={false}
				query={draft}
				{catalogue}
				onchange={(next) => (draft = next)}
			/>
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer class="flex-wrap items-center">
			<Button type="button" variant="outline" onclick={() => (open = false)}>Cancel</Button>
			<Button type="button" onclick={apply}>Use these conditions</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

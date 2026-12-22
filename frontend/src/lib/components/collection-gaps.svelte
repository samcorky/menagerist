<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowRight, Eye, EyeOff, ScanSearch } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		dismissCollectionFinding,
		listCollectionFindings,
		restoreCollectionFinding,
		startCollectionScan,
		type CollectionFindingResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { connectionLine, haveOf, missingLine } from '$lib/collection-gaps';
	import { isMoving } from '$lib/enrichment-runs';
	import { sourcesWaiting } from '$lib/sources-waiting.svelte';
	import { Button } from '$lib/components/ui/button/index.js';

	// What a scan found: collections, directors and authors the person has several works of but
	// not all. Each opens the source's own page for it, where a missing work can be added.

	let { count = $bindable(null) }: { count?: number | null } = $props();

	let findings = $state<CollectionFindingResponse[]>([]);
	let setAside = $state<CollectionFindingResponse[]>([]);
	let showSetAside = $state(false);
	let busy = $state(false);

	const gaps = $derived(findings.filter((f) => f.kind === 'gap'));
	const connections = $derived(findings.filter((f) => f.kind === 'connection'));
	const scanning = $derived(
		sourcesWaiting.runs.some((run) => run.kind === 'scan' && isMoving(run))
	);

	async function load() {
		const [open, aside] = await Promise.all([
			listCollectionFindings(),
			listCollectionFindings({ query: { dismissed: true } })
		]);
		if (open.data) findings = open.data;
		if (aside.data) setAside = aside.data;
		if (open.data) count = open.data.length;
	}

	function fail(result: { error?: unknown; response?: Response | null }) {
		toast.error(result.response ? errorMessage(result.error) : networkAwareError(result).title);
	}

	async function scan() {
		if (busy || scanning) return;
		busy = true;
		const result = await startCollectionScan();
		busy = false;
		if (result.error) return fail(result);
		toast.success('Looking through your collection');
		await sourcesWaiting.refresh();
	}

	async function setAsideOrBack(gap: CollectionFindingResponse, restore: boolean) {
		const result = restore
			? await restoreCollectionFinding({ path: { finding_id: gap.id } })
			: await dismissCollectionFinding({ path: { finding_id: gap.id } });
		if (result.error) return fail(result);
		await load();
	}

	$effect(() => {
		void load();
	});

	// While a scan is going, look again for what it has found so far.
	$effect(() => {
		if (!scanning) return;
		const id = setInterval(() => {
			void sourcesWaiting.refresh();
			void load();
		}, 4000);
		return () => {
			clearInterval(id);
			void load();
		};
	});
</script>

{#snippet row(gap: CollectionFindingResponse, restore: boolean)}
	<li class="flex items-center gap-2 pr-2">
		<a
			href={gap.item_id
				? resolve('/items/[id]', { id: gap.item_id })
				: resolve('/sources/[provider]/[kind]/[id]', {
						provider: gap.provider,
						kind: gap.hub_kind,
						id: gap.hub_id
					})}
			class="flex min-w-0 flex-1 items-center gap-3 px-3 py-3 hover:bg-accent focus-visible:bg-accent"
		>
			<span class="min-w-0 flex-1">
				<span class="block text-sm font-medium">{gap.hub_title}</span>
				{#if gap.kind === 'connection'}
					<span class="block text-xs text-muted-foreground">{connectionLine(gap)}</span>
					<span class="block truncate text-xs text-muted-foreground">
						{gap.missing.map((p) => p.title).join(', ')}
					</span>
				{:else}
					<span class="block text-xs text-muted-foreground">
						You have {haveOf(gap)}
						{gap.group_label.toLowerCase()}
					</span>
					<span class="block truncate text-xs text-muted-foreground">
						Missing: {missingLine(gap)}
					</span>
				{/if}
			</span>
			<ArrowRight class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
		</a>
		<Button
			variant="ghost"
			size="icon"
			aria-label={restore ? `Bring back ${gap.hub_title}` : `Set aside ${gap.hub_title}`}
			title={restore ? 'Bring back' : 'Set aside'}
			onclick={() => setAsideOrBack(gap, restore)}
		>
			{#if restore}<Eye class="size-4" aria-hidden="true" />{:else}<EyeOff
					class="size-4"
					aria-hidden="true"
				/>{/if}
		</Button>
	</li>
{/snippet}

<section aria-label="Gaps in your collection" class="flex flex-col gap-2">
	<div class="flex items-center gap-2">
		<h2 class="min-w-0 flex-1 font-medium">Gaps in your collection</h2>
		<Button variant="outline" size="sm" disabled={busy || scanning} onclick={scan}>
			<ScanSearch class="size-4" aria-hidden="true" />
			{scanning ? 'Looking…' : 'Scan my collection'}
		</Button>
	</div>
	<p class="text-sm text-muted-foreground">
		Where you have two or more of a collection, director or author's works, the rest that the
		sources list. Open one to add what you are missing.
	</p>
	{#if gaps.length > 0}
		<ul class="divide-y overflow-hidden rounded-xl border bg-card">
			{#each gaps as gap (gap.id)}
				{@render row(gap, false)}
			{/each}
		</ul>
	{:else if count !== null}
		<p class="rounded-xl border bg-card p-4 text-sm text-muted-foreground">
			No gaps found yet. Scan your collection to look for them.
		</p>
	{/if}
	{#if connections.length > 0}
		<h2 class="mt-2 font-medium">Connections you could make</h2>
		<p class="text-sm text-muted-foreground">
			Items whose cast or crew include several people you have, but are not connected to them. Open
			the item to connect them.
		</p>
		<ul class="divide-y overflow-hidden rounded-xl border bg-card" aria-label="Connections">
			{#each connections as connection (connection.id)}
				{@render row(connection, false)}
			{/each}
		</ul>
	{/if}
	{#if setAside.length > 0}
		<Button
			variant="ghost"
			size="sm"
			class="self-start"
			aria-expanded={showSetAside}
			onclick={() => (showSetAside = !showSetAside)}
		>
			{showSetAside ? 'Hide' : 'Show'} set aside ({setAside.length})
		</Button>
		{#if showSetAside}
			<ul class="divide-y overflow-hidden rounded-xl border bg-card" aria-label="Set aside">
				{#each setAside as gap (gap.id)}
					{@render row(gap, true)}
				{/each}
			</ul>
		{/if}
	{/if}
</section>

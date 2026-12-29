<script lang="ts">
	import { ChevronDown, RefreshCw } from '@lucide/svelte';
	import { SvelteMap, SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		applyItemComparison,
		compareItemSources,
		refreshItemLinks,
		type ApplyComparisonRequest,
		type CombinedReviewResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import CollapsibleSection from '$lib/components/collapsible-section.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Card from '$lib/components/ui/card/index.js';
	import * as Collapsible from '$lib/components/ui/collapsible/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import {
		addBody,
		addFieldBody,
		agreementWords,
		hasSources,
		matchingWords,
		moreWords,
		panelGroups,
		sourceCard,
		type NewFact,
		type PanelRow
	} from '$lib/sources-panel';
	import { announceApplied } from '$lib/undo-enrichment';

	// What each of the item's linked sources said when it was last read (#1786), with a button to
	// add a value. It reads only what is kept on the item's matches, so opening it asks no source;
	// Refresh reads a source again now.
	// `version` is the item's, so the panel reads again whenever the item changes elsewhere.
	let {
		itemId,
		version,
		onChanged
	}: { itemId: string; version: string | undefined; onChanged: () => void } = $props();

	let review = $state<CombinedReviewResponse | null>(null);
	let failure = $state<string | null>(null);
	let now = $state(new Date());
	const refreshing = new SvelteSet<string>();
	// The add under way: one at a time, as each needs the review read after the last.
	let adding = $state<string | null>(null);
	// Only the newest read is shown, so an older one that answers late cannot replace it.
	let reads = 0;
	// Why a refresh just now could not read a source, by source.
	const unread = new SvelteMap<string, string>();

	const cards = $derived(review ? review.sources.map((state) => sourceCard(state, now)) : []);
	const groups = $derived(
		review ? panelGroups(review) : { toAdd: [], disagree: [], newFields: [], matching: [] }
	);
	const TOGGLE =
		'flex items-center gap-1.5 rounded-md py-1 text-sm font-medium text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:outline-none pointer-coarse:min-h-11';
	const shown = $derived(review !== null && hasSources(review));

	$effect(() => {
		void version;
		void load();
	});

	async function load() {
		const read = ++reads;
		const result = await compareItemSources({ path: { item_id: itemId }, body: { kept: true } });
		if (read !== reads) return;
		now = new Date();
		if (result.error || !result.data) {
			// An item whose type has no sources has nothing to show here.
			if (result.response?.status === 404) review = null;
			else failure = networkAwareError(result).description ?? "Couldn't read what was kept.";
			return;
		}
		failure = null;
		review = result.data;
	}

	async function refresh(providers: string[]) {
		for (const provider of providers) refreshing.add(provider);
		const result = await refreshItemLinks({
			path: { item_id: itemId },
			body: { providers, fresh: true }
		});
		for (const provider of providers) {
			refreshing.delete(provider);
			unread.delete(provider);
		}
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		for (const failed of result.data.failed) unread.set(failed.provider, failed.message);
		// A picture kept from a source changes the item's cover, so the page reads it again.
		if (result.data.pictures > 0) onChanged();
		await load();
	}

	async function apply(key: string, body: ApplyComparisonRequest, count = 1) {
		if (adding !== null) return;
		adding = key;
		try {
			await applied(body, count);
		} finally {
			adding = null;
		}
	}

	async function applied(body: ApplyComparisonRequest, count: number) {
		const result = await applyItemComparison({ path: { item_id: itemId }, body });
		if (result.error || !result.data) {
			if (result.response?.status === 409) {
				toast.error('This item changed while you were looking', {
					description: 'What your sources say has been read again, so you can check it.'
				});
			} else {
				const { title, description } = networkAwareError(result);
				toast.error(title, { description });
			}
			await load();
			return;
		}
		onChanged();
		announceApplied(itemId, count, result.data.group_id, () => {
			onChanged();
			void load();
		});
		await load();
	}

	function addValue(target: string, provider: string | null) {
		if (review) void apply(`${target}:${provider ?? ''}`, addBody(review, target, provider));
	}

	function addField(fact: NewFact) {
		if (review) void apply(`new:${fact.provider}:${fact.sourceField}`, addFieldBody(review, fact));
	}

	const refreshable = $derived(
		cards.filter((card) => card.refreshable).map((card) => card.provider)
	);
</script>

{#if shown || failure}
	<Card.Root data-testid="sources-panel">
		<Card.Content>
			<CollapsibleSection id="sources-panel" title="From your sources" defaultOpen={false}>
				{#snippet actions()}
					{#if refreshable.length > 1}
						<Button
							variant="outline"
							size="sm"
							class="pointer-coarse:min-h-11"
							aria-disabled={refreshing.size > 0}
							onclick={() => refreshing.size === 0 && void refresh(refreshable)}
						>
							<RefreshCw aria-hidden="true" />
							Refresh all
						</Button>
					{/if}
				{/snippet}
				{#if failure}
					<p class="text-sm text-destructive">{failure}</p>
				{:else}
					<ul class="mb-2 grid gap-3 sm:grid-cols-[repeat(auto-fill,minmax(13rem,1fr))]">
						{#each cards as card (card.provider)}
							<li
								class="flex flex-col gap-2 rounded-lg border p-3"
								data-testid="sources-panel-source"
							>
								<div>
									<p class="font-medium">{card.label}</p>
									{#if card.when && card.readAt}
										<time
											class="block text-sm text-muted-foreground"
											datetime={card.readAt}
											title={card.exact}
										>
											{card.when}
										</time>
									{/if}
								</div>
								{#if card.refreshable}
									<Button
										variant="outline"
										size="sm"
										class="self-start pointer-coarse:min-h-11"
										aria-disabled={refreshing.has(card.provider)}
										onclick={() => !refreshing.has(card.provider) && void refresh([card.provider])}
									>
										{#if refreshing.has(card.provider)}
											<Spinner aria-hidden="true" />
											Refreshing…
										{:else}
											<RefreshCw aria-hidden="true" />
											Refresh
										{/if}
									</Button>
								{/if}
								{#if unread.has(card.provider)}
									<p class="text-xs text-amber-700 dark:text-amber-300" role="status">
										Couldn't be read just now: {unread.get(card.provider)}{card.when
											? ' Showing what it gave before.'
											: ''}
									</p>
								{:else if card.note}
									<p class="text-xs text-muted-foreground">{card.note}</p>
								{:else if card.attribution}
									<p class="text-xs text-muted-foreground">{card.attribution}</p>
								{/if}
							</li>
						{/each}
					</ul>

					{#if groups.toAdd.length || groups.disagree.length || groups.newFields.length || groups.matching.length}
						<div class="space-y-4" data-testid="sources-panel-facts">
							{#if groups.toAdd.length}
								<section aria-labelledby="sources-panel-add">
									<h3 id="sources-panel-add" class="text-sm font-semibold">
										To add <span class="font-normal text-muted-foreground">
											({groups.toAdd.length})
										</span>
									</h3>
									<ul class="divide-y">
										{#each groups.toAdd as row (row.target)}
											{@render factRow(row)}
										{/each}
									</ul>
								</section>
							{/if}
							{#if groups.disagree.length}
								<section aria-labelledby="sources-panel-disagree">
									<h3 id="sources-panel-disagree" class="text-sm font-semibold">
										Sources disagree
										<span class="font-normal text-muted-foreground">
											({groups.disagree.length})
										</span>
									</h3>
									<ul class="divide-y">
										{#each groups.disagree as row (row.target)}
											{@render factRow(row)}
										{/each}
									</ul>
								</section>
							{/if}
							{#if groups.newFields.length}
								<section aria-labelledby="sources-panel-new" class="space-y-1">
									<h3 id="sources-panel-new" class="text-sm font-semibold">Not a field yet</h3>
									{#each groups.newFields as group (group.source)}
										<Collapsible.Root>
											<Collapsible.Trigger class={TOGGLE}>
												<ChevronDown
													class="size-4 transition-transform [[data-state=closed]_&]:-rotate-90"
													aria-hidden="true"
												/>
												{moreWords(group)}
											</Collapsible.Trigger>
											<Collapsible.Content>
												<ul class="divide-y">
													{#each group.facts as fact (`${fact.provider}:${fact.sourceField}`)}
														{@render newFactRow(fact)}
													{/each}
												</ul>
											</Collapsible.Content>
										</Collapsible.Root>
									{/each}
								</section>
							{/if}
							{#if groups.matching.length}
								<Collapsible.Root>
									<Collapsible.Trigger class={TOGGLE}>
										<ChevronDown
											class="size-4 transition-transform [[data-state=closed]_&]:-rotate-90"
											aria-hidden="true"
										/>
										{matchingWords(groups.matching)}
									</Collapsible.Trigger>
									<Collapsible.Content>
										<ul class="divide-y">
											{#each groups.matching as row (row.target)}
												{@render factRow(row)}
											{/each}
										</ul>
									</Collapsible.Content>
								</Collapsible.Root>
							{/if}
						</div>
					{:else if cards.some((card) => card.when)}
						<p class="text-sm text-muted-foreground">Nothing from your sources to add.</p>
					{/if}
				{/if}
			</CollapsibleSection>
		</Card.Content>
	</Card.Root>
{/if}

{#snippet factRow(row: PanelRow)}
	<li
		class={[
			'grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-3 sm:grid-cols-[10rem_minmax(0,1fr)_auto]',
			row.action === 'have' && 'text-muted-foreground'
		]}
	>
		<span class="col-span-2 font-medium sm:col-span-1">{row.label}</span>
		<div class="min-w-0 text-sm">
			{#if row.action === 'choose'}
				<ul class="space-y-1">
					{#each row.values as value (value.provider)}
						<li class="flex flex-wrap items-center gap-2">
							<span class="break-words">{value.text}</span>
							<span class="text-xs text-muted-foreground">· {value.label}</span>
							<Button
								variant="outline"
								size="sm"
								class="pointer-coarse:min-h-11"
								aria-label="Use {value.text} from {value.label} for {row.label}"
								aria-disabled={adding !== null}
								onclick={() => addValue(row.target, value.provider)}
							>
								Use
							</Button>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="break-words">{row.values[0]?.text}</p>
				<p class="text-xs text-muted-foreground">{agreementWords(row)}</p>
			{/if}
		</div>
		{#if row.action === 'add'}
			<Button
				size="sm"
				class="justify-self-end pointer-coarse:min-h-11"
				aria-label="{row.replaces ? 'Replace' : 'Add'} {row.label}"
				aria-disabled={adding !== null}
				onclick={() => addValue(row.target, row.merged ? null : row.values[0].provider)}
			>
				{row.replaces ? 'Replace' : 'Add'}
			</Button>
		{:else}
			<span></span>
		{/if}
	</li>
{/snippet}

{#snippet newFactRow(fact: NewFact)}
	<li
		class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-3 sm:grid-cols-[10rem_minmax(0,1fr)_auto]"
	>
		<span class="col-span-2 font-medium sm:col-span-1">
			{fact.label}
			<span class="text-xs font-normal text-muted-foreground">(no field yet)</span>
		</span>
		<div class="min-w-0 text-sm">
			<p class="break-words">{fact.text}</p>
			<p class="text-xs text-muted-foreground">{fact.source}</p>
		</div>
		<Button
			variant="outline"
			size="sm"
			class="justify-self-end pointer-coarse:min-h-11"
			aria-label="Add {fact.label} as a field"
			aria-disabled={adding !== null}
			onclick={() => addField(fact)}
		>
			Add as a field
		</Button>
	</li>
{/snippet}

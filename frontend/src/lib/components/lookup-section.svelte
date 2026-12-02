<script lang="ts">
	import { ArrowLeft } from '@lucide/svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import {
		lookUpRecords,
		type EnrichmentProviderResponse,
		type LookupGroupResponse,
		type LookupRecordResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { addFromRecord } from '$lib/add-from-record';
	import {
		askedKinds,
		groupHeading,
		groupNote,
		kindChips,
		lookOnly,
		orderedGroups,
		recordAction,
		requestBody,
		toggled
	} from '$lib/lookup-view';
	import RecordAction from '$lib/components/record-action.svelte';
	import SourceCredits from '$lib/components/source-credits.svelte';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';

	// What the search popup shows when a person looks for their words at their sources: a chip for
	// each kind of record they can look in, then the records found, a group for each kind. The
	// first lookup names no kinds, so the server asks those the person's item types use; ticking a
	// chip asks again for exactly the kinds ticked.
	let {
		text,
		providers,
		types,
		onback,
		onleave
	}: {
		text: string;
		providers: readonly EnrichmentProviderResponse[];
		types: readonly NodeTypeResponse[];
		/** Back to the popup's own results. */
		onback: () => void;
		/** The popup is to close: an item was opened or added. */
		onleave: () => void;
	} = $props();

	let groups = $state<LookupGroupResponse[]>([]);
	let asked = $state<ReadonlySet<string>>(new Set());
	let loading = $state(true);
	let failure = $state<string | null>(null);
	let adding = $state(false);
	let seq = 0;

	const chips = $derived(kindChips(providers, asked));
	const shown = $derived(orderedGroups(groups));

	async function ask(chosen: ReadonlySet<string> | null) {
		const mine = ++seq;
		loading = true;
		failure = null;
		const result = await lookUpRecords({ body: requestBody(text, chosen) });
		if (mine !== seq) return;
		loading = false;
		if (result.error || !result.data) {
			failure = result.response ? errorMessage(result.error) : networkAwareError(result).title;
			return;
		}
		groups = result.data;
		asked = askedKinds(groups);
	}

	// Looks up once for the words this section was opened with.
	$effect(() => {
		void ask(null);
		return () => seq++;
	});

	function toggle(chip: { key: string }) {
		void ask(toggled(asked, chip));
	}

	function open(itemId: string) {
		onleave();
		void goto(resolve('/items/[id]', { id: itemId }));
	}

	async function add(
		group: LookupGroupResponse,
		record: LookupRecordResponse,
		type: NodeTypeResponse
	) {
		adding = true;
		const path = await addFromRecord(record, group.provider, type);
		adding = false;
		if (!path) return;
		onleave();
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- `path` is resolved; only the query is added
		void goto(path);
	}
</script>

<section aria-label="Look up at your sources" class="flex flex-col gap-2 pt-2" data-testid="lookup">
	<div class="flex items-center gap-2 px-1">
		<Button variant="ghost" size="sm" onclick={onback} class="pointer-coarse:min-h-11">
			<ArrowLeft class="size-4" aria-hidden="true" />
			Back to results
		</Button>
		<p class="min-w-0 flex-1 truncate text-sm text-muted-foreground">“{text}” at your sources</p>
	</div>

	{#if chips.length > 0}
		<ul class="flex flex-wrap gap-1.5 px-1" aria-label="Kinds of record to look in">
			{#each chips as chip (chip.key)}
				<li>
					<Button
						variant={chip.pressed ? 'secondary' : 'outline'}
						size="sm"
						aria-pressed={chip.pressed}
						class="h-7 rounded-full px-3 text-xs pointer-coarse:min-h-11"
						onclick={() => toggle(chip)}
					>
						{chip.label}
						<span class="text-muted-foreground">{chip.source}</span>
					</Button>
				</li>
			{/each}
		</ul>
	{/if}

	<div class="max-h-[40dvh] overflow-y-auto" aria-busy={loading}>
		{#if loading}
			<div class="flex justify-center py-6" role="status" aria-label="Looking">
				<Spinner class="size-5" />
			</div>
		{:else if failure}
			<div class="flex items-center justify-between gap-2 px-2 py-3 text-sm">
				<span class="text-muted-foreground">{failure}</span>
				<Button variant="outline" size="sm" onclick={() => ask(asked.size ? asked : null)}>
					Try again
				</Button>
			</div>
		{:else}
			{#each shown as group (`${group.provider}:${group.kind}`)}
				{@const note = groupNote(group)}
				<section class="py-1" aria-label={groupHeading(group)}>
					<h3 class="px-3 py-1.5 text-xs font-medium text-muted-foreground">
						{groupHeading(group)}
					</h3>
					{#if note}
						<p class="px-3 pb-2 text-sm text-muted-foreground">{note}</p>
					{:else}
						<ul class="divide-y">
							{#each group.records as record (record.external_id)}
								<li>
									<SourceRecordCard candidate={record} source={group.provider_label} withPictures>
										{#snippet action({ describedby })}
											<RecordAction
												action={recordAction(group, record)}
												title={record.title}
												{types}
												{describedby}
												busy={adding}
												onopen={open}
												onadd={(type) => void add(group, record, type)}
											/>
										{/snippet}
									</SourceRecordCard>
								</li>
							{/each}
						</ul>
						{#if lookOnly(group)}
							<p class="px-3 pt-1 pb-2 text-xs text-muted-foreground">
								None of your item types takes these yet. Open one at its source.
							</p>
						{/if}
					{/if}
				</section>
			{/each}
		{/if}
	</div>

	<SourceCredits {providers} class="border-t px-3 pt-2" />
</section>

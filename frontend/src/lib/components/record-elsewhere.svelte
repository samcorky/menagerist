<script lang="ts">
	import { resolve } from '$app/paths';
	import { RefreshCw } from '@lucide/svelte';
	import { onMount } from 'svelte';
	import {
		findSourceRecordElsewhere,
		type LookupGroupResponse,
		type LookupRecordResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { recordAction, recordKey } from '$lib/lookup-view';
	import { editionOf, haveLine } from '$lib/source-record-view';
	import LinkYours from '$lib/components/link-yours.svelte';
	import RecordAction from '$lib/components/record-action.svelte';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { Button } from '$lib/components/ui/button/index.js';

	// The same record at the person's other sources (#1043), asked for as the page opens: only
	// records a shared id confirms are shown, so there is nothing for a person to look for. A
	// source that could not be asked can be tried again. Draw it keyed by the record, so another
	// record starts afresh.
	let {
		provider,
		kind,
		id,
		types,
		adding = null,
		groups = $bindable(null),
		onopen,
		onadd
	}: {
		provider: string;
		kind: string;
		id: string;
		/** The person's item types, to name the ones that can take a record. */
		types: readonly NodeTypeResponse[];
		/** The record being added, by `recordKey`; none can be added meanwhile. */
		adding?: string | null;
		/** What the other sources answered; null until asked. */
		groups?: LookupGroupResponse[] | null;
		onopen: (itemId: string) => void;
		onadd: (record: LookupRecordResponse, source: string, type: NodeTypeResponse) => void;
	} = $props();

	let asking = $state(false);
	let failure = $state<string | null>(null);
	// A source that could not be asked is worth another try.
	const retry = $derived(groups?.some((group) => group.failure) ?? false);

	onMount(() => {
		// A record the page already holds the answer for is not asked again.
		if (groups === null) void find();
	});

	async function find() {
		if (asking) return;
		asking = true;
		failure = null;
		const result = await findSourceRecordElsewhere({
			path: { provider, kind, external_id: id }
		});
		asking = false;
		if (result.error || !result.data) {
			failure = result.response ? errorMessage(result.error) : networkAwareError(result).title;
			return;
		}
		groups = result.data;
	}

	function editionHref(record: LookupRecordResponse): string | undefined {
		const item = editionOf(record);
		return item ? resolve('/items/[id]', { id: item }) : undefined;
	}
</script>

<div class="flex flex-col gap-4">
	{#if retry}
		<Button
			variant="outline"
			size="sm"
			class="self-start pointer-coarse:min-h-11"
			aria-disabled={asking}
			onclick={find}
		>
			<RefreshCw class="size-4" aria-hidden="true" />
			Try your other sources again
		</Button>
	{/if}
	<div aria-live="polite" class="text-sm text-muted-foreground empty:hidden">
		{#if asking}
			Asking your other sources…
		{:else if failure}
			{failure}
		{/if}
	</div>
	{#each groups ?? [] as group (group.provider)}
		<section aria-label="Also at {group.provider_label}" class="flex flex-col gap-2">
			<div class="flex flex-wrap items-baseline justify-between gap-x-3">
				<h2 class="font-medium">Also at {group.provider_label}</h2>
				{#if group.records.length > 0}
					<p class="text-sm text-muted-foreground">{haveLine(group)}</p>
				{/if}
			</div>
			{#if group.failure}
				<p class="text-sm text-muted-foreground">{group.failure}</p>
			{/if}
			<ul class="grid gap-2 sm:grid-cols-2">
				{#each group.records as record (record.external_id)}
					<li class="min-w-0 overflow-hidden rounded-xl border bg-card">
						<SourceRecordCard
							candidate={record}
							source={group.provider_label}
							href={resolve('/sources/[provider]/[kind]/[id]', {
								provider: group.provider,
								kind: group.kind,
								id: record.external_id
							})}
							editionHref={editionHref(record)}
							withPictures
						>
							{#snippet action({ describedby, stretch })}
								<RecordAction
									action={recordAction(group, record)}
									title={record.title}
									{types}
									{describedby}
									{stretch}
									busy={adding !== null}
									working={adding === recordKey(group.provider, record.external_id)}
									{onopen}
									onadd={(type) => onadd(record, group.provider, type)}
								/>
								<LinkYours
									itemIds={record.item_ids}
									provider={group.provider}
									providerLabel={group.provider_label}
									kind={group.kind}
									externalId={record.external_id}
									title={record.title}
								/>
							{/snippet}
						</SourceRecordCard>
					</li>
				{/each}
			</ul>
		</section>
	{/each}
</div>

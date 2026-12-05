<script lang="ts">
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		applyItemComparison,
		compareItemSources,
		type CombinedReviewResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import CombinedRow from '$lib/components/combined-row.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import {
		applyComparisonBody,
		choicesFor,
		sourceNote,
		splitRows,
		tickAllEmpty,
		tickedCount,
		type CombinedChoices
	} from '$lib/combined-review';
	import { sourceFieldName, valueText } from '$lib/review';
	import { announceApplied } from '$lib/undo-enrichment';

	// What all of the item's sources say, field by field. Nothing is written until Apply, and an
	// apply can be undone from the toast that follows it.
	let {
		open,
		itemId,
		onOpenChange,
		onChanged
	}: {
		open: boolean;
		itemId: string;
		onOpenChange: (open: boolean) => void;
		/** The item was changed by an apply or put back by an undo. */
		onChanged: () => void;
	} = $props();

	let review = $state<CombinedReviewResponse | null>(null);
	let choices = $state<CombinedChoices>({ ticks: {}, picks: {} });
	// Fields the person ticked or picked, and the targets they chose, kept across a re-read.
	const touched = new SvelteSet<string>();
	let mappings = $state<Record<string, Record<string, string>>>({});
	let loading = $state(false);
	let applying = $state(false);
	let failure = $state<string | null>(null);
	let showSettled = $state(false);

	// Only the latest read may land, so choosing quickly cannot show an older answer.
	let requestId = 0;

	// Each opening starts afresh. What the read uses is not tracked.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			review = null;
			touched.clear();
			mappings = {};
			choices = { ticks: {}, picks: {} };
			showSettled = false;
			void load();
		});
	});

	async function load() {
		const mine = ++requestId;
		loading = true;
		failure = null;
		const result = await compareItemSources({ path: { node_id: itemId }, body: { mappings } });
		if (mine !== requestId) return;
		loading = false;
		if (result.error || !result.data) {
			review = null;
			failure = networkAwareError(result).description ?? errorMessage(result.error);
			return;
		}
		review = result.data;
		choices = choicesFor(result.data, touched, choices);
	}

	function tick(field: string, on: boolean) {
		touched.add(field);
		choices = { ...choices, ticks: { ...choices.ticks, [field]: on } };
	}

	function pick(field: string, provider: string) {
		touched.add(field);
		// Picking a source's value means it is wanted.
		choices = {
			ticks: { ...choices.ticks, [field]: true },
			picks: { ...choices.picks, [field]: provider }
		};
	}

	function place(provider: string, sourceField: string, target: string) {
		mappings = { ...mappings, [provider]: { ...mappings[provider], [sourceField]: target } };
		touched.add(target);
		choices = { ...choices, ticks: { ...choices.ticks, [target]: true } };
		void load();
	}

	function acceptEmpty() {
		if (!review) return;
		choices = { ...choices, ticks: tickAllEmpty(review, choices.ticks) };
		for (const row of review.rows) touched.add(row.target);
	}

	async function apply() {
		if (!review) return;
		applying = true;
		const count = tickedCount(review, choices.ticks);
		const result = await applyItemComparison({
			path: { node_id: itemId },
			body: applyComparisonBody(review, choices, {}, mappings)
		});
		applying = false;
		if (result.error || !result.data) {
			if (result.response?.status === 409) {
				toast.error('This item changed while you were looking', {
					description: 'The review has been read again, so you can check it before applying.'
				});
				await load();
				return;
			}
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		onOpenChange(false);
		onChanged();
		announceApplied(itemId, count, result.data.undo_id, onChanged);
	}

	const labels = $derived(
		Object.fromEntries((review?.sources ?? []).map((s) => [s.provider, s.label]))
	);
	const notes = $derived((review?.sources ?? []).flatMap((s) => sourceNote(s) ?? []));
	const credits = $derived(
		(review?.sources ?? []).flatMap((s) => (s.status === 'read' ? (s.attribution ?? []) : []))
	);
	const split = $derived(splitRows(review?.rows ?? []));
	const shown = $derived(showSettled ? [...split.open, ...split.settled] : split.open);
	const count = $derived(review ? tickedCount(review, choices.ticks) : 0);
	const hasEmpty = $derived(split.open.some((row) => row.status === 'new'));
</script>

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content title="Fill in from your sources" size="xl">
		<div class="mt-2 space-y-3" aria-live="polite">
			{#if loading && !review}
				<p class="text-sm text-muted-foreground">Looking…</p>
			{:else if failure}
				<div class="space-y-2">
					<p class="text-sm text-destructive">{failure}</p>
					<Button type="button" variant="outline" onclick={() => void load()}>Try again</Button>
				</div>
			{:else if review}
				{#if notes.length > 0}
					<ul class="space-y-1 rounded-lg border bg-muted/40 px-3 py-2 text-sm">
						{#each notes as note (note)}
							<li class="break-words">{note}</li>
						{/each}
					</ul>
				{/if}
				{#if review.rows.length === 0}
					<p class="text-sm text-muted-foreground">Your sources have nothing to fill in.</p>
				{:else if split.open.length === 0}
					<p class="text-sm text-muted-foreground">Everything is already as your sources say.</p>
				{/if}
				{#if shown.length > 0}
					<ul class="divide-y rounded-xl border" class:opacity-60={loading}>
						{#each shown as row (row.target)}
							<CombinedRow
								{row}
								label={review.fields[row.target] ?? row.target}
								sources={labels}
								ticked={choices.ticks[row.target] === true}
								pick={choices.picks[row.target] ?? null}
								ontick={(on) => tick(row.target, on)}
								onpick={(provider) => pick(row.target, provider)}
							/>
						{/each}
					</ul>
				{/if}
				{#if split.settled.length > 0}
					<Button
						type="button"
						variant="ghost"
						size="sm"
						class="pointer-coarse:min-h-11"
						aria-expanded={showSettled}
						onclick={() => (showSettled = !showSettled)}
					>
						{split.settled.length} already the same
					</Button>
				{/if}
				{#if review.unmapped.length > 0}
					<details class="rounded-xl border px-3 py-2">
						<summary class="cursor-pointer text-sm font-medium pointer-coarse:min-h-11">
							Not placed ({review.unmapped.length})
						</summary>
						<ul class="divide-y">
							{#each review.unmapped as found (`${found.provider}:${found.source_field}`)}
								<li class="flex flex-wrap items-center justify-between gap-2 py-2">
									<div class="min-w-0 flex-1 basis-40 text-sm">
										<p class="break-words">
											{sourceFieldName(found.source_field)}: {valueText(found.value)}
										</p>
										<p class="text-xs text-muted-foreground">
											{labels[found.provider] ?? found.provider}
										</p>
									</div>
									{#if found.options.length > 0}
										<NativeSelect.Root
											aria-label="Where {sourceFieldName(found.source_field)} from {labels[
												found.provider
											] ?? found.provider} goes"
											value=""
											onchange={(e) =>
												e.currentTarget.value &&
												place(found.provider, found.source_field, e.currentTarget.value)}
										>
											<NativeSelect.Option value="">Choose a field…</NativeSelect.Option>
											{#each found.options as option (option)}
												<NativeSelect.Option value={option}>
													{review.fields[option] ?? option}
												</NativeSelect.Option>
											{/each}
										</NativeSelect.Root>
									{:else}
										<p class="text-sm text-muted-foreground">No field fits</p>
									{/if}
								</li>
							{/each}
						</ul>
					</details>
				{/if}
				{#each credits as credit (credit)}
					<p class="text-xs text-muted-foreground">{credit}</p>
				{/each}
			{/if}
		</div>
		<div class="mt-4 flex flex-wrap items-center justify-between gap-2">
			<div>
				{#if hasEmpty}
					<Button type="button" variant="ghost" onclick={acceptEmpty}>Accept all empty</Button>
				{/if}
			</div>
			<div class="flex gap-2">
				<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
				<Button
					type="button"
					disabled={applying || loading || count === 0}
					onclick={() => void apply()}
				>
					{applying ? 'Applying…' : `Apply (${count})`}
				</Button>
			</div>
		</div>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

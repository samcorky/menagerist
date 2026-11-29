<script lang="ts">
	import { Plus, RotateCcw, SlidersHorizontal, X } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { aggregateNodes, type NodeMeasureResponse } from '$lib/api/client';
	import type { PreferenceOutcome } from '$lib/preferences.svelte';
	import type { Query } from '$lib/query/types';
	import IconButton from '$lib/components/icon-button.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import type { Catalogue } from '$lib/query/fields';
	import {
		MAX_TOTALS,
		automaticTotals,
		describeTotal,
		formatResult,
		functionLabel,
		functionsFor,
		shownTotals,
		totalChoices,
		totalField,
		totalKey,
		type Total,
		type TotalFunction
	} from '$lib/totals';

	let {
		title,
		label = 'Totals',
		query,
		chosen,
		catalogue,
		typeSlugs,
		itemCount,
		refreshKey,
		onsave
	}: {
		/** A heading, where the strip is not under one already. */
		title?: string;
		/** The name of the region, to tell strips apart where a page has several. */
		label?: string;
		/** The items the totals are taken over. */
		query: Query;
		/** The person's own totals, or null for the automatic ones. */
		chosen: Total[] | null;
		catalogue: Catalogue;
		/** The slugs of the item types among those items, from the type counts. */
		typeSlugs: readonly string[];
		/** How many items there are; with none the strip shows nothing. */
		itemCount: number;
		/** Changes when the items or the totals behind them do, to read the totals again. */
		refreshKey: string;
		/** Keep the totals the person chose (null: automatic); says why when it cannot. */
		onsave: (next: Total[] | null) => Promise<PreferenceOutcome>;
	} = $props();

	const automatic = $derived(automaticTotals(catalogue, typeSlugs));
	const totals = $derived(shownTotals(chosen, automatic));
	const choices = $derived(totalChoices(catalogue));
	const hasItems = $derived(itemCount > 0);

	let editing = $state(false);
	// What each shown total came to, by its key: removing one must not move the rest's values.
	let results = $state<Record<string, NodeMeasureResponse | 'unavailable'>>({});
	let failed = $state(false);
	let saving = $state(false);
	let readSeq = 0;

	// Read the totals again whenever the collection, what it shows or its contents change.
	const readKey = $derived(`${refreshKey}|${itemCount}|${JSON.stringify(totals.map(totalKey))}`);

	$effect(() => {
		void readKey;
		const measures = $state.snapshot(totals);
		if (measures.length === 0 || !catalogue.loaded) {
			// Whatever is still being read is for totals that are no longer shown.
			readSeq += 1;
			results = {};
			failed = false;
			return;
		}
		void read(measures);
	});

	async function read(measures: Total[]) {
		const seq = ++readSeq;
		const whole = await aggregateNodes({ body: { query, measures } });
		// A newer read has started: this answer is for totals that are no longer shown.
		if (seq !== readSeq) return;
		if (whole.data) {
			results = Object.fromEntries(measures.map((m, i) => [totalKey(m), whole.data.measures[i]]));
			failed = false;
			return;
		}
		if (whole.response?.status !== 400) {
			results = {};
			failed = true;
			return;
		}
		// The server refuses the whole request when one total no longer works (its field
		// changed kind, say), so ask for each alone and mark only the one that cannot.
		const each =
			measures.length === 1
				? [whole]
				: await Promise.all(
						measures.map((m) => aggregateNodes({ body: { query, measures: [m] } }))
					);
		if (seq !== readSeq) return;
		results = Object.fromEntries(
			measures.map((m, i) => [totalKey(m), each[i].data?.measures[0] ?? 'unavailable'])
		);
		failed = false;
	}

	async function save(next: Total[] | null, done: string) {
		if (saving) return false;
		saving = true;
		const outcome = await onsave(next);
		saving = false;
		if (!outcome.ok) {
			toast.error(outcome.message);
			return false;
		}
		toast.success(done);
		return true;
	}

	function remove(total: Total) {
		const key = totalKey(total);
		void save(
			totals.filter((t) => totalKey(t) !== key),
			'Total removed'
		);
	}

	function useAutomatic() {
		void save(null, 'Showing the automatic totals');
	}

	// Add a total.
	let addOpen = $state(false);
	let fieldValue = $state('');
	let fn = $state<TotalFunction>('sum');
	const addId = $props.id();

	const chosenField = $derived(choices.find((c) => c.value === fieldValue));
	const functions = $derived(chosenField ? functionsFor(chosenField.kind) : []);
	const alreadyShown = $derived(
		chosenField !== undefined &&
			totals.some((t) => totalKey(t) === totalKey({ fn, ...chosenField.field }))
	);
	const full = $derived(totals.length >= MAX_TOTALS);

	function openAdd() {
		fieldValue = choices[0]?.value ?? '';
		fn = functionsFor(choices[0]?.kind ?? '')[0] ?? 'sum';
		addOpen = true;
	}

	function pickField(value: string) {
		fieldValue = value;
		const options = functionsFor(choices.find((c) => c.value === value)?.kind ?? '');
		if (!options.includes(fn)) fn = options[0] ?? 'sum';
	}

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (!chosenField || alreadyShown || full) return;
		const added: Total = { fn, ...chosenField.field };
		if (await save([...totals, added], 'Total added')) addOpen = false;
	}

	const rows = $derived(
		totals.map((total) => {
			const field = totalField(total, catalogue);
			const result = results[totalKey(total)];
			return {
				total,
				label: describeTotal(total, catalogue),
				values:
					result === undefined
						? null
						: result === 'unavailable'
							? ('unavailable' as const)
							: formatResult(result, field)
			};
		})
	);
</script>

{#if hasItems && (totals.length > 0 || choices.length > 0)}
	<section aria-label={label} class="mt-3 flex flex-col gap-2">
		{#if title}
			<h2 class="font-heading text-lg font-semibold">{title}</h2>
		{/if}
		<div class="flex flex-wrap items-start gap-x-8 gap-y-3">
			{#each rows as row (totalKey(row.total))}
				<div class="flex min-w-24 items-start gap-1">
					<div>
						<p class="text-xs text-muted-foreground">{row.label}</p>
						{#if row.values === 'unavailable'}
							<p class="text-sm text-muted-foreground">Can't be worked out</p>
						{:else if row.values}
							<p class="flex flex-wrap gap-x-2 text-lg font-semibold tabular-nums">
								{#each row.values as value, i (value.currency ?? i)}
									{#if i > 0}<span class="text-muted-foreground" aria-hidden="true">·</span>{/if}
									<span>{value.text}</span>
								{/each}
							</p>
						{:else if failed}
							<p class="text-lg text-muted-foreground">–</p>
						{:else}
							<p class="h-7 w-16 animate-pulse rounded bg-muted" aria-hidden="true"></p>
						{/if}
					</div>
					{#if editing}
						<IconButton
							label="Remove {row.label}"
							labelOnTouch={false}
							disabled={saving}
							onclick={() => remove(row.total)}
						>
							<X />
						</IconButton>
					{/if}
				</div>
			{/each}
			<div class="flex flex-wrap items-center gap-1 self-center">
				{#if editing}
					{#if choices.length > 0 && !full}
						<Button variant="outline" size="sm" disabled={saving} onclick={openAdd}>
							<Plus /> Add a total
						</Button>
					{/if}
					{#if chosen !== null}
						<Button variant="ghost" size="sm" disabled={saving} onclick={useAutomatic}>
							<RotateCcw /> Use automatic totals
						</Button>
					{/if}
					<Button variant="ghost" size="sm" onclick={() => (editing = false)}>Done</Button>
				{:else if totals.length === 0}
					<p class="text-sm text-muted-foreground">No totals shown.</p>
					{#if choices.length > 0}
						<Button variant="outline" size="sm" onclick={openAdd}>
							<Plus /> Add a total
						</Button>
					{/if}
					{#if chosen !== null}
						<Button variant="ghost" size="sm" disabled={saving} onclick={useAutomatic}>
							<RotateCcw /> Use automatic totals
						</Button>
					{/if}
				{:else}
					<IconButton
						label="Edit totals"
						labelOnTouch={false}
						aria-expanded={false}
						onclick={() => (editing = true)}
					>
						<SlidersHorizontal />
					</IconButton>
				{/if}
			</div>
		</div>
		{#if failed}
			<p class="text-sm text-muted-foreground">
				Couldn't work out the totals.
				<Button variant="link" class="h-auto p-0" onclick={() => read($state.snapshot(totals))}>
					Try again
				</Button>
			</p>
		{/if}
	</section>
{/if}

<ResponsiveDialog.Root bind:open={addOpen}>
	<ResponsiveDialog.Content title="Add a total" size="md">
		<form class="mt-4 space-y-4" onsubmit={add}>
			<div class="space-y-1.5">
				<Label for="{addId}-field">Field</Label>
				<NativeSelect.Root
					id="{addId}-field"
					value={fieldValue}
					onchange={(e) => pickField(e.currentTarget.value)}
				>
					{#each choices as choice (choice.value)}
						<NativeSelect.Option value={choice.value}>{choice.label}</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
			</div>
			<div class="space-y-1.5">
				<Label for="{addId}-fn">Show the</Label>
				<NativeSelect.Root
					id="{addId}-fn"
					value={fn}
					onchange={(e) => (fn = e.currentTarget.value as TotalFunction)}
				>
					{#each functions as option (option)}
						<NativeSelect.Option value={option}>
							{functionLabel(option, chosenField?.kind ?? null)}
						</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
			</div>
			{#if alreadyShown}
				<p class="text-sm text-muted-foreground">That total is already shown.</p>
			{/if}
			<p class="text-sm text-muted-foreground">
				Money is never converted: each currency gets its own total.
			</p>
			<div class="flex justify-end gap-2">
				<Button type="button" variant="outline" onclick={() => (addOpen = false)}>Cancel</Button>
				<Button type="submit" disabled={saving || alreadyShown || !chosenField}>
					{saving ? 'Adding…' : 'Add total'}
				</Button>
			</div>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

<script lang="ts">
	import { Plus, RotateCcw, SlidersHorizontal, X } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		aggregateNodes,
		type NodeMeasureResponse,
		type NodeGroupByRequest
	} from '$lib/api/client';
	import type { PreferenceOutcome } from '$lib/preferences.svelte';
	import type { Query } from '$lib/query/types';
	import ProgressBar from '$lib/components/progress-bar.svelte';
	import IconButton from '$lib/components/icon-button.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { onMount } from 'svelte';
	import { ConnectionLookups } from '$lib/query/connection-lookups.svelte';
	import { buildCatalogue, type Catalogue } from '$lib/query/fields';
	import {
		MAX_TOTALS,
		SPLIT_LIMIT,
		automaticTotals,
		breakdownOf,
		describeTotal,
		formatResult,
		functionLabel,
		CONNECTIONS_KIND,
		ITEMS_KIND,
		functionsFor,
		measureOf,
		measuredTotals,
		PROGRESS_KIND,
		progressParts,
		shownTotals,
		splitLabel,
		splitName,
		isPlacePart,
		isSplit,
		PLACE_PARTS,
		splitsOf,
		totalChoices,
		totalField,
		totalKey,
		type Breakdown,
		type Total,
		type TotalFunction
	} from '$lib/totals';

	let {
		title,
		label = 'Totals',
		canReset = true,
		countAlone = false,
		quietAdd = false,
		query,
		chosen,
		catalogue: itemCatalogue,
		typeSlugs,
		itemCount,
		refreshKey,
		onsave
	}: {
		/** A heading, where the strip is not under one already. */
		title?: string;
		/** The name of the region, to tell strips apart where a page has several. */
		label?: string;
		/** Whether Use automatic totals is offered; a card has no automatic totals. */
		canReset?: boolean;
		/** Offer totals even where no field can be totalled, since items can always be counted. */
		countAlone?: boolean;
		/**
		 * Where nothing can be totalled and none is shown, offer only a small "Add a total" button
		 * (counting items, split by type or tag), not a totals area with nothing in it.
		 */
		quietAdd?: boolean;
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

	// The connection types are read once, so a total may read a connection's fields.
	const lookups = new ConnectionLookups();
	onMount(() => void lookups.loadRelationships());
	const catalogue = $derived<Catalogue>({
		...itemCatalogue,
		connections: lookups.relationships ? buildCatalogue(lookups.relationships) : null
	});
	const automatic = $derived(automaticTotals(catalogue, typeSlugs));
	const totals = $derived(shownTotals(chosen, automatic));
	// Only the fields of the types the items are of, and of any total already chosen.
	const choices = $derived(totalChoices(catalogue, typeSlugs, chosen ?? []));
	const hasItems = $derived(itemCount > 0);
	// Counting items is always possible, so it alone does not make the strip worth showing.
	const hasFields = $derived(
		countAlone || choices.some((c) => c.kind !== ITEMS_KIND && c.kind !== CONNECTIONS_KIND)
	);
	// Whether a total can be added: a field to total, or (quietly) counting the items.
	const canAdd = $derived(hasFields || quietAdd);
	// Nothing to show and nothing to total but the count: only the button, no heading or text.
	const quiet = $derived(quietAdd && !hasFields && totals.length === 0);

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
		// Counting items needs no field, so it does not wait for the item types to load.
		if (measures.length === 0 || (!catalogue.loaded && measures.some((m) => m.fn !== 'count'))) {
			// Whatever is still being read is for totals that are no longer shown.
			readSeq += 1;
			results = {};
			breakdowns = {};
			failed = false;
			return;
		}
		void read(measuredTotals(measures, catalogue));
	});

	/** What each split total came to for each group, by the total's key. */
	let breakdowns = $state<Record<string, Breakdown | 'unavailable'>>({});

	type Answer = Awaited<ReturnType<typeof aggregateNodes>>;

	/** Asks for the measures over the items, or (with `by`) for each group of them. */
	const ask = (measures: Total[], group?: NodeGroupByRequest): Promise<Answer> =>
		aggregateNodes({
			body: {
				query,
				measures: measures.map(measureOf),
				...(group ? { group_by: { ...group, order: 'count', limit: SPLIT_LIMIT } } : {})
			}
		});

	/**
	 * One request for the measures, and what each came to by its key. The server refuses the whole
	 * request when one total no longer works (its field changed kind, say), so ask for each alone
	 * and mark only the one that cannot. Null when the request failed for another reason.
	 */
	async function answers(measures: Total[], group?: NodeGroupByRequest) {
		const whole = await ask(measures, group);
		const each = whole.data
			? null
			: whole.response?.status !== 400
				? undefined
				: measures.length === 1
					? [whole]
					: await Promise.all(measures.map((m) => ask([m], group)));
		if (each === undefined) return null;
		return measures.map((m, i) => {
			const answer = each ? each[i] : whole;
			const index = each ? 0 : i;
			return { key: totalKey(m), data: answer.data, index };
		});
	}

	async function read(measures: Total[]) {
		const seq = ++readSeq;
		const splits = splitsOf(measures);
		const [whole, ...split] = await Promise.all([
			answers(measures),
			...splits.map((s) => answers(s.totals, s.group))
		]);
		// A newer read has started: this answer is for totals that are no longer shown.
		if (seq !== readSeq) return;
		if (whole === null || split.some((s) => s === null)) {
			results = {};
			breakdowns = {};
			failed = true;
			return;
		}
		results = Object.fromEntries(
			whole.map(({ key, data, index }) => [key, data?.measures[index] ?? 'unavailable'])
		);
		breakdowns = Object.fromEntries(
			split.flatMap((list) =>
				(list ?? []).map(({ key, data, index }) => [
					key,
					(data && breakdownOf(data, index)) || 'unavailable'
				])
			)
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
	/** What the dialog's Split by holds: '', 'type', 'tag', 'connection' or `part:type/key`. */
	let by = $state('');
	const addId = $props.id();

	const chosenField = $derived(choices.find((c) => c.value === fieldValue));
	const functions = $derived(chosenField ? functionsFor(chosenField.kind) : []);
	const alreadyShown = $derived(
		chosenField !== undefined &&
			totals.some((t) => totalKey(t) === totalKey({ fn, ...chosenField.field, ...splitPart() }))
	);
	const full = $derived(totals.length >= MAX_TOTALS);

	/** The split chosen in the dialog, as the part of a total that says so. */
	const splitPart = (): Pick<Total, 'by' | 'of'> => {
		if (by === '') return {};
		if (isSplit(by)) return { by };
		const [part, value] = by.split(/:(.*)/);
		if (!isPlacePart(part)) return {};
		// The field totalled needs no saying again.
		const of = value === fieldValue ? undefined : choices.find((c) => c.value === value)?.field;
		return of ? { by: part, of } : { by: part };
	};

	// Splitting by where something is: each part of each location field's address.
	const placeSplits = $derived(
		choices
			.filter((choice) => choice.kind === 'location' && choice.field.on === undefined)
			.flatMap((choice) =>
				PLACE_PARTS.map((part) => ({
					value: `${part}:${choice.value}`,
					label: `${splitLabel(part)} of ${choice.label}`
				}))
			)
	);

	function openAdd() {
		by = '';
		fieldValue = choices[0]?.value ?? '';
		fn = functionsFor(choices[0]?.kind ?? '')[0] ?? 'sum';
		addOpen = true;
	}

	function pickField(value: string) {
		fieldValue = value;
		by = '';
		const options = functionsFor(choices.find((c) => c.value === value)?.kind ?? '');
		if (!options.includes(fn)) fn = options[0] ?? 'sum';
	}

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (!chosenField || alreadyShown || full) return;
		// A progress total is one figure out of another, so it is not split.
		const split = chosenField.kind === PROGRESS_KIND ? {} : splitPart();
		const added: Total = { fn, ...chosenField.field, ...split };
		if (await save([...totals, added], 'Total added')) addOpen = false;
	}

	const rows = $derived(
		totals.map((total) => {
			const field = totalField(total, catalogue);
			const result = results[totalKey(total)];
			const split = breakdowns[totalKey(total)];
			const name = describeTotal(total, catalogue);
			// A country's list looks much like any other, so the title says what it is split by.
			const place = isPlacePart(total.by) ? ` by ${splitLabel(total.by).toLowerCase()}` : '';
			// A group where nothing has (or lacks) a place says nothing.
			const counted = (total.fn === 'count' && total.key) || total.fn === 'missing';
			// A progress total is its two sums, worded as one figure.
			const parts = progressParts(total, catalogue);
			const done = parts ? results[totalKey(parts.done)] : undefined;
			const outOf = parts ? results[totalKey(parts.total)] : undefined;
			const figures =
				done && outOf && done !== 'unavailable' && outOf !== 'unavailable'
					? { done: Number(done.value ?? 0), total: Number(outOf.value ?? 0) }
					: null;
			return {
				progress:
					figures && figures.total > 0
						? {
								...figures,
								percent: Math.round(Math.min(Math.max(figures.done / figures.total, 0), 1) * 100)
							}
						: null,
				total,
				label: `${name}${place}`,
				splitName: `${name} by ${splitName(total, catalogue)}`,
				split:
					split === undefined || split === 'unavailable'
						? null
						: {
								rows: split.rows
									.filter((r) => !counted || r.measure.value !== 0)
									.map((r) => ({
										label: r.label,
										text: formatResult(r.measure, field)
											.map((v) => v.text)
											.join(' · ')
									})),
								other: split.other
									? {
											groups: split.other.groups,
											text: formatResult(split.other.measure, field)
												.map((v) => v.text)
												.join(' · ')
										}
									: null
							},
				values: parts
					? done === undefined || outOf === undefined
						? null
						: done === 'unavailable' || outOf === 'unavailable'
							? ('unavailable' as const)
							: [
									{
										text: figures && figures.total > 0 ? `${figures.done} of ${figures.total}` : '–'
									}
								]
					: result === undefined
						? null
						: result === 'unavailable'
							? ('unavailable' as const)
							: formatResult(result, field)
			};
		})
	);
</script>

{#if hasItems && (totals.length > 0 || canAdd)}
	<section aria-label={label} class="{quiet ? 'mt-1' : 'mt-3'} flex flex-col gap-2">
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
						{#if row.progress}
							<ProgressBar
								percent={row.progress.percent}
								label="{row.label}: {row.progress.done} of {row.progress.total}"
								showPercent={false}
								compact
								class="mt-1 w-32"
							/>
						{/if}
						{#if row.split && row.split.rows.length > 0}
							<div role="group" aria-label={row.splitName}>
								<dl class="mt-1 grid grid-cols-[auto_auto] justify-start gap-x-3 text-xs">
									{#each row.split.rows as group (group.label)}
										<dt class="text-muted-foreground">{group.label}</dt>
										<dd class="tabular-nums">{group.text}</dd>
									{/each}
									{#if row.split.other}
										<dt class="text-muted-foreground">
											Other ({row.split.other.groups})
										</dt>
										<dd class="tabular-nums">{row.split.other.text}</dd>
									{/if}
								</dl>
							</div>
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
					{#if canAdd && !full}
						<Button variant="outline" size="sm" disabled={saving} onclick={openAdd}>
							<Plus /> Add a total
						</Button>
					{/if}
					{#if chosen !== null && canReset}
						<Button variant="ghost" size="sm" disabled={saving} onclick={useAutomatic}>
							<RotateCcw /> Use automatic totals
						</Button>
					{/if}
					<Button variant="ghost" size="sm" onclick={() => (editing = false)}>Done</Button>
				{:else if totals.length === 0}
					{#if !quiet}
						<p class="text-sm text-muted-foreground">No totals shown.</p>
					{/if}
					{#if canAdd}
						<Button variant={quiet ? 'ghost' : 'outline'} size="sm" onclick={openAdd}>
							<Plus /> Add a total
						</Button>
					{/if}
					{#if chosen !== null && canReset}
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
	<ResponsiveDialog.Content title="Add a total" size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={add}>
			<ResponsiveDialog.Body class="space-y-4 px-1">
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
				<div
					class="space-y-1.5"
					hidden={chosenField?.kind === ITEMS_KIND || chosenField?.kind === CONNECTIONS_KIND}
				>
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
				{#if chosenField?.kind !== PROGRESS_KIND}
					<div class="space-y-1.5">
						<Label for="{addId}-by">Split by</Label>
						<NativeSelect.Root
							id="{addId}-by"
							value={by}
							onchange={(e) => (by = e.currentTarget.value)}
						>
							<NativeSelect.Option value="">Nothing: one figure</NativeSelect.Option>
							<NativeSelect.Option value="type">{splitLabel('type')}</NativeSelect.Option>
							<NativeSelect.Option value="tag">{splitLabel('tag')}</NativeSelect.Option>
							{#if chosenField?.field.on === 'connections'}
								<NativeSelect.Option value="connection">
									{splitLabel('connection')}
								</NativeSelect.Option>
							{/if}
							{#each placeSplits as option (option.value)}
								<NativeSelect.Option value={option.value}>{option.label}</NativeSelect.Option>
							{/each}
						</NativeSelect.Root>
					</div>
				{/if}
				{#if alreadyShown}
					<p class="text-sm text-muted-foreground">That total is already shown.</p>
				{/if}
				{#if chosenField?.kind === 'money'}
					<p class="text-sm text-muted-foreground">
						Money is never converted: each currency gets its own total.
					</p>
				{/if}
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => (addOpen = false)}>Cancel</Button>
				<Button type="submit" disabled={saving || alreadyShown || !chosenField}>
					{saving ? 'Adding…' : 'Add total'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

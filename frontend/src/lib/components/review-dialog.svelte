<script lang="ts">
	import ChoiceOffers from '$lib/components/choice-offers.svelte';
	import { choiceRows, withChoice, withoutChoice, type ChoiceRow } from '$lib/choice-offers';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		applyReview,
		reviewItem,
		type NewChoiceRequest,
		type NewFieldRequest,
		type PlaceResponse,
		type ReviewResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import ReviewRow from '$lib/components/review-row.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import {
		acceptAllEmpty,
		applyBody,
		canApply,
		choicesFor,
		redirect,
		summary,
		type Choices
	} from '$lib/review';
	import { newField, type NewFieldKind } from '$lib/new-field';
	import { placesBody, withoutPlace, withPlace, type PlaceChoices } from '$lib/place-choices';
	import { announceApplied } from '$lib/undo-enrichment';

	// Review what a record at a source would change on an item, field by field. Nothing is
	// written until Apply, and an apply can be undone from the toast that follows it.
	let {
		open,
		itemId,
		provider,
		providerLabel,
		recordId = null,
		onOpenChange,
		onChanged
	}: {
		open: boolean;
		itemId: string;
		/** Key and name of the source. */
		provider: string;
		providerLabel: string;
		/** The record to look at; without one, the record the item is already matched to. */
		recordId?: string | null;
		onOpenChange: (open: boolean) => void;
		/** The item was changed by an apply or put back by an undo. */
		onChanged: () => void;
	} = $props();

	let review = $state<ReviewResponse | null>(null);
	let choices = $state<Choices>({ ticks: {}, targets: {} });
	// Fields the person ticked or unticked, and the targets they chose, kept across a re-read.
	const touched = new SvelteSet<string>();
	let redirected = $state<Record<string, string>>({});
	let newFields = $state<NewFieldRequest[]>([]);
	let newChoices = $state<NewChoiceRequest[]>([]);
	let places = $state<PlaceChoices>({});
	let loading = $state(false);
	let applying = $state(false);
	let failure = $state<string | null>(null);

	// Only the latest read may land, so choosing quickly cannot show an older answer.
	let requestId = 0;

	// Each opening starts afresh. What the read uses is not tracked, so choosing does not
	// start another one by itself.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			review = null;
			touched.clear();
			redirected = {};
			newFields = [];
			newChoices = [];
			places = {};
			choices = { ticks: {}, targets: {} };
			void load();
		});
	});

	/**
	 * Read the review with the choices made so far. With `keep`, a refusal leaves the review on
	 * screen and is returned, for whoever asked to say.
	 */
	async function load({ keep = false } = {}): Promise<string | null> {
		const mine = ++requestId;
		loading = true;
		failure = null;
		const result = await reviewItem({
			path: { item_id: itemId },
			body: {
				provider,
				external_id: recordId ?? undefined,
				mapping: redirected,
				new_fields: newFields,
				new_choices: newChoices,
				places: placesBody(places)
			}
		});
		if (mine !== requestId) return null;
		loading = false;
		if (result.error || !result.data) {
			const why = networkAwareError(result).description ?? errorMessage(result.error);
			if (keep) return why;
			review = null;
			failure = why;
			return why;
		}
		review = result.data;
		choices = choicesFor(result.data, touched, choices);
		return null;
	}

	async function addField(sourceField: string, label: string, kind: NewFieldKind) {
		if (!review) return null;
		const before = { newFields, redirected, choices };
		const added = newField(label, kind, review.taken_keys);
		newFields = [...newFields, added];
		redirected = redirect(redirected, sourceField, added.key);
		touched.add(sourceField);
		choices = { ...choices, ticks: { ...choices.ticks, [sourceField]: true } };
		const problem = await load({ keep: true });
		if (problem !== null) ({ newFields, redirected, choices } = before);
		return problem;
	}

	/** Add a value as a choice, or take that back, and read the review with it. */
	async function chooseNew(row: ChoiceRow, add: boolean) {
		if (!review) return;
		const before = { newChoices, choices };
		const field = review.choice_offers.find((o) => o.target === row.target)?.source_field;
		newChoices = add ? withChoice(newChoices, row) : withoutChoice(newChoices, row);
		if (add && field) {
			touched.add(field);
			choices = { ...choices, ticks: { ...choices.ticks, [field]: true } };
		}
		const problem = await load({ keep: true });
		if (problem !== null) {
			({ newChoices, choices } = before);
			toast.error("Couldn't add that choice", { description: problem });
		}
	}

	/** Read the review again with a place chosen for a name, or taken back. */
	async function choosePlaces(next: PlaceChoices) {
		const before = places;
		places = next;
		const problem = await load({ keep: true });
		if (problem !== null) {
			places = before;
			toast.error("Couldn't use that place", { description: problem });
		}
	}

	const place = (field: string, from: string, found: PlaceResponse) =>
		void choosePlaces(withPlace(places, field, from, found));

	function tick(field: string, on: boolean) {
		touched.add(field);
		choices = { ...choices, ticks: { ...choices.ticks, [field]: on } };
	}

	function chooseTarget(field: string, target: string) {
		redirected = redirect(redirected, field, target);
		// Saying where a field goes means it is wanted.
		touched.add(field);
		choices = { ...choices, ticks: { ...choices.ticks, [field]: true } };
		void load();
	}

	function tickAllEmpty() {
		if (!review) return;
		const ticks = acceptAllEmpty(review, choices.ticks);
		for (const row of review.rows) touched.add(row.source_field);
		choices = { ...choices, ticks };
	}

	async function apply() {
		if (!review || !canApply(review, choices.ticks)) return;
		applying = true;
		const count = summary(review, choices.ticks);
		const result = await applyReview({
			path: { item_id: itemId },
			body: applyBody(review, choices.ticks, provider, newFields, newChoices, places)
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
		announceApplied(itemId, count, result.data.group_id, onChanged);
	}

	const hasEmpty = $derived(!!review?.rows.some((r) => r.target !== null && r.status === 'new'));
</script>

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content title="Fill in from {providerLabel}" size="xl" pinned>
		<ResponsiveDialog.Body class="space-y-3 px-1" aria-live="polite">
			{#if loading && !review}
				<p class="text-sm text-muted-foreground">Looking…</p>
			{:else if failure}
				<div class="space-y-2">
					<p class="text-sm text-destructive">{failure}</p>
					<Button type="button" variant="outline" onclick={() => void load()}>Try again</Button>
				</div>
			{:else if review}
				{#if !review.can_apply}
					<p class="rounded-lg border bg-muted/40 px-3 py-2 text-sm">
						{providerLabel}'s terms do not let its values be kept on an item, so you can look at
						them here but not apply them.
					</p>
				{/if}
				{#if review.rows.length === 0}
					<p class="text-sm text-muted-foreground">The source has nothing for this record.</p>
				{:else}
					<div
						class="hidden grid-cols-[1.5rem_8rem_1fr_1fr_12rem] gap-x-3 px-3 text-xs font-medium text-muted-foreground md:grid"
					>
						<span></span><span>Field</span><span>Now</span><span>From the source</span><span>
							Goes to
						</span>
					</div>
					<ul class={['divide-y rounded-xl border', loading && 'opacity-60']}>
						{#each review.rows as row (row.source_field)}
							<ReviewRow
								{row}
								fields={review.fields}
								own={review.own_fields}
								ticked={choices.ticks[row.source_field] === true}
								readonly={!review.can_apply}
								ontick={(on) => tick(row.source_field, on)}
								ontarget={(target) => chooseTarget(row.source_field, target)}
								onadd={(label, kind) => addField(row.source_field, label, kind)}
								lookedUp={places[row.source_field]?.from ?? null}
								onplace={(from, found) => place(row.source_field, from, found)}
								onunplace={() => void choosePlaces(withoutPlace(places, row.source_field))}
							/>
						{/each}
					</ul>
				{/if}
				<ChoiceOffers
					rows={choiceRows(review.choice_offers, newChoices)}
					fields={review.fields}
					busy={loading}
					onchange={(row, add) => void chooseNew(row, add)}
				/>
				{#if review.attribution}
					<p class="text-xs text-muted-foreground">{review.attribution}</p>
				{/if}
			{/if}
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer class="flex-wrap items-center justify-between">
			<div>
				{#if review && review.can_apply && hasEmpty}
					<Button type="button" variant="ghost" onclick={tickAllEmpty}>Accept all empty</Button>
				{/if}
			</div>
			<div class="flex gap-2">
				<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
				<Button
					type="button"
					disabled={applying || loading || !review || !canApply(review, choices.ticks)}
					onclick={() => void apply()}
				>
					{applying
						? 'Applying…'
						: review?.can_apply
							? `Apply (${summary(review, choices.ticks)})`
							: 'Apply'}
				</Button>
			</div>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

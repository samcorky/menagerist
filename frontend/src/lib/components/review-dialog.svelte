<script lang="ts">
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import { applyReview, reviewItem, undoReview, type ReviewResponse } from '$lib/api/client';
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

	const UNDO_TOAST_MS = 10000;

	let review = $state<ReviewResponse | null>(null);
	let choices = $state<Choices>({ ticks: {}, targets: {} });
	// Fields the person ticked or unticked, and the targets they chose, kept across a re-read.
	const touched = new SvelteSet<string>();
	let redirected = $state<Record<string, string>>({});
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
			choices = { ticks: {}, targets: {} };
			void load();
		});
	});

	async function load() {
		const mine = ++requestId;
		loading = true;
		failure = null;
		const result = await reviewItem({
			path: { node_id: itemId },
			body: {
				provider,
				external_id: recordId ?? undefined,
				mapping: redirected
			}
		});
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
			path: { node_id: itemId },
			body: applyBody(review, choices.ticks, provider)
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
		const undoId = result.data.undo_id;
		toast.success(count === 1 ? 'Filled in 1 field' : `Filled in ${count} fields`, {
			duration: UNDO_TOAST_MS,
			action: undoId ? { label: 'Undo', onClick: () => void undo(undoId) } : undefined
		});
	}

	async function undo(undoId: string) {
		const result = await undoReview({
			path: { node_id: itemId },
			body: { undo_id: undoId }
		});
		if (result.error) {
			toast.error("Couldn't undo", {
				description:
					result.response?.status === 409
						? 'The item has changed since, so it was left as it is.'
						: errorMessage(result.error)
			});
			return;
		}
		toast.success('Put back as it was');
		onChanged();
	}

	const hasEmpty = $derived(!!review?.rows.some((r) => r.target !== null && r.status === 'new'));
</script>

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content title="Fill in from {providerLabel}" size="xl">
		<div class="mt-2 space-y-3" aria-live="polite">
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
					<ul class="divide-y rounded-xl border" class:opacity-60={loading}>
						{#each review.rows as row (row.source_field)}
							<ReviewRow
								{row}
								fields={review.fields}
								ticked={choices.ticks[row.source_field] === true}
								readonly={!review.can_apply}
								ontick={(on) => tick(row.source_field, on)}
								ontarget={(target) => chooseTarget(row.source_field, target)}
							/>
						{/each}
					</ul>
				{/if}
				{#if review.attribution}
					<p class="text-xs text-muted-foreground">{review.attribution}</p>
				{/if}
			{/if}
		</div>
		<div class="mt-4 flex flex-wrap items-center justify-between gap-2">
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
		</div>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

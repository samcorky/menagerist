<script lang="ts">
	import ChoiceOffers from '$lib/components/choice-offers.svelte';
	import { choiceRows, withChoice, withoutChoice, type ChoiceRow } from '$lib/choice-offers';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		applyItemComparison,
		compareItemSources,
		type PlaceResponse,
		type CombinedReviewResponse,
		type NewChoiceRequest,
		type NewFieldRequest
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import CombinedRow from '$lib/components/combined-row.svelte';
	import UnplacedValue from '$lib/components/unplaced-value.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import {
		appliedWords,
		applyComparisonBody,
		choicesFor,
		NO_PICTURES,
		pictureKey,
		sourceNote,
		sourcePlacesBody,
		splitRows,
		tickAllEmpty,
		tickedCount,
		tickedPictures,
		withCover,
		withPictureTick,
		type CombinedChoices,
		type PictureChoices
	} from '$lib/combined-review';
	import { newField, pointingElsewhere, type NewFieldKind } from '$lib/new-field';
	import { withoutPlace, withPlace, type PlaceChoices } from '$lib/place-choices';
	import { announceApplied } from '$lib/undo-enrichment';

	// What all of the item's sources say, field by field, or one of them with `only`. Nothing is
	// written until Apply, and an apply can be undone from the toast that follows it.
	let {
		open,
		itemId,
		only = null,
		onOpenChange,
		onChanged
	}: {
		open: boolean;
		itemId: string;
		/** One source to fill in from, and a record there to read instead of the linked one. */
		only?: { provider: string; label: string; record?: string | null } | null;
		onOpenChange: (open: boolean) => void;
		/** The item was changed by an apply or put back by an undo. */
		onChanged: () => void;
	} = $props();

	// What the review is asked for besides the person's choices: one source and its record.
	const asked = $derived({
		...(only && { providers: [only.provider] }),
		...(only?.record && { records: { [only.provider]: only.record } })
	});

	let review = $state<CombinedReviewResponse | null>(null);
	let choices = $state<CombinedChoices>({ ticks: {}, picks: {} });
	// Fields the person ticked or picked, and the targets they chose, kept across a re-read.
	const touched = new SvelteSet<string>();
	let mappings = $state<Record<string, Record<string, string>>>({});
	let newFields = $state<NewFieldRequest[]>([]);
	let newChoices = $state<NewChoiceRequest[]>([]);
	let places = $state<Record<string, PlaceChoices>>({});
	let loading = $state(false);
	let applying = $state(false);
	let failure = $state<string | null>(null);
	let showSettled = $state(false);
	// Every field the sources have, placed or not, so any can be sent somewhere else.
	let showAll = $state(false);
	let pictureChoices = $state<PictureChoices>(NO_PICTURES);
	// A picture a source cannot serve is not offered to be kept.
	const unreadable = new SvelteSet<string>();

	// Only the latest read may land, so choosing quickly cannot show an older answer.
	let requestId = 0;

	// Each opening starts afresh. What the read uses is not tracked.
	$effect(() => {
		if (!open) return;
		untrack(() => {
			review = null;
			touched.clear();
			mappings = {};
			newFields = [];
			newChoices = [];
			places = {};
			choices = { ticks: {}, picks: {} };
			pictureChoices = NO_PICTURES;
			unreadable.clear();
			showSettled = false;
			showAll = false;
			void load();
		});
	});

	/**
	 * Read the comparison with the choices made so far. With `keep`, a refusal leaves the review
	 * on screen and is returned, for whoever asked to say.
	 */
	async function load({ keep = false } = {}): Promise<string | null> {
		const mine = ++requestId;
		loading = true;
		failure = null;
		const result = await compareItemSources({
			path: { item_id: itemId },
			body: {
				...asked,
				mappings,
				new_fields: newFields,
				new_choices: newChoices,
				places: sourcePlacesBody(places)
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

	/** Add a value as a choice, or take that back, and read the review with it. */
	async function chooseNew(row: ChoiceRow, add: boolean) {
		const before = { newChoices, choices };
		newChoices = add ? withChoice(newChoices, row) : withoutChoice(newChoices, row);
		if (add) {
			touched.add(row.target);
			choices = { ...choices, ticks: { ...choices.ticks, [row.target]: true } };
		}
		const problem = await load({ keep: true });
		if (problem !== null) {
			({ newChoices, choices } = before);
			toast.error("Couldn't add that choice", { description: problem });
		}
	}

	async function addField(
		provider: string,
		sourceField: string,
		label: string,
		kind: NewFieldKind
	) {
		if (!review) return null;
		const before = { newFields, mappings, choices };
		const added = newField(label, kind, review.taken_keys);
		newFields = [...newFields, added];
		send(provider, sourceField, added.key);
		const problem = await load({ keep: true });
		if (problem !== null) ({ newFields, mappings, choices } = before);
		return problem;
	}

	function dropField(key: string) {
		newFields = newFields.filter((added) => added.key !== key);
		mappings = pointingElsewhere(mappings, key);
		touched.delete(key);
		void load();
	}

	function tick(field: string, on: boolean) {
		touched.add(field);
		choices = { ...choices, ticks: { ...choices.ticks, [field]: on } };
	}

	function pick(field: string, provider: string | null) {
		touched.add(field);
		// Picking a source's value means it is wanted.
		choices = {
			ticks: { ...choices.ticks, [field]: true },
			picks: { ...choices.picks, [field]: provider }
		};
	}

	function send(provider: string, sourceField: string, target: string) {
		mappings = { ...mappings, [provider]: { ...mappings[provider], [sourceField]: target } };
		touched.add(target);
		choices = { ...choices, ticks: { ...choices.ticks, [target]: true } };
	}

	function place(provider: string, sourceField: string, target: string) {
		send(provider, sourceField, target);
		void load();
	}

	/** Read the comparison again with a place chosen for a name, or taken back. */
	async function choosePlaces(provider: string, next: PlaceChoices) {
		const before = places;
		places = { ...places, [provider]: next };
		const problem = await load({ keep: true });
		if (problem !== null) {
			places = before;
			toast.error("Couldn't use that place", { description: problem });
		}
	}

	function chooseFor(provider: string, field: string, from: string, found: PlaceResponse) {
		void choosePlaces(provider, withPlace(places[provider] ?? {}, field, from, found));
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
			path: { item_id: itemId },
			body: applyComparisonBody(
				review,
				choices,
				asked,
				mappings,
				newFields,
				newChoices,
				pictureChoices,
				places
			)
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
		announceApplied(itemId, count, result.data.group_id, onChanged, {
			title: appliedWords(count, result.data.pictures)
		});
		for (const problem of result.data.problems) {
			toast.warning("Couldn't keep a picture", { description: problem });
		}
	}

	const labels = $derived(
		Object.fromEntries((review?.sources ?? []).map((s) => [s.provider, s.label]))
	);
	const notes = $derived((review?.sources ?? []).flatMap((s) => sourceNote(s) ?? []));
	const credits = $derived(
		(review?.sources ?? []).flatMap((s) => (s.status === 'read' ? (s.attribution ?? []) : []))
	);
	const split = $derived(splitRows(review?.rows ?? []));
	const sourceFields = $derived(review ? [...review.unmapped, ...review.placed] : []);
	const shown = $derived(showSettled ? [...split.open, ...split.settled] : split.open);
	const pictures = $derived((review?.pictures ?? []).filter((p) => !unreadable.has(pictureKey(p))));
	const keptPictures = $derived(review ? tickedPictures(review, pictureChoices).length : 0);
	const count = $derived((review ? tickedCount(review, choices.ticks) : 0) + keptPictures);
	const hasEmpty = $derived(split.open.some((row) => row.status === 'new'));
</script>

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content
		title={only ? `Fill in from ${only.label}` : 'Fill in from your sources'}
		size="xl"
		pinned
	>
		<ResponsiveDialog.Body class="space-y-3 px-1" aria-live="polite">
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
				{#if review.rows.length === 0 && pictures.length === 0}
					<p class="text-sm text-muted-foreground">Your sources have nothing to fill in.</p>
				{:else if review.rows.length > 0 && split.open.length === 0}
					<p class="text-sm text-muted-foreground">Everything is already as your sources say.</p>
				{/if}
				{#if shown.length > 0}
					<ul class={['divide-y rounded-xl border', loading && 'opacity-60']}>
						{#each shown as row (row.target)}
							<CombinedRow
								{row}
								label={review.fields[row.target] ?? row.target}
								sources={labels}
								ticked={choices.ticks[row.target] === true}
								pick={choices.picks[row.target] ?? null}
								ontick={(on) => tick(row.target, on)}
								onpick={(provider) => pick(row.target, provider)}
								ondrop={newFields.some((added) => added.key === row.target)
									? () => dropField(row.target)
									: undefined}
							/>
						{/each}
					</ul>
				{/if}
				{#if pictures.length > 0 && review}
					<section aria-label="Pictures" data-testid="review-pictures" class="space-y-2">
						<h3 class="text-sm font-semibold">Pictures</h3>
						<p class="text-xs text-muted-foreground">
							Kept as the item's own photos, so they work offline. A picture may carry its
							publisher's rights.
						</p>
						<ul class="grid grid-cols-2 gap-3 sm:grid-cols-4">
							{#each pictures as picture (pictureKey(picture))}
								{const key = $derived(pictureKey(picture))}
								<li
									class="flex min-w-0 flex-col gap-1.5 rounded-2xl border bg-card p-2"
									data-testid="review-picture"
								>
									<div class="relative overflow-hidden rounded-xl bg-muted/40">
										<img
											src={picture.image_url}
											alt=""
											loading="lazy"
											onerror={() => unreadable.add(key)}
											class="aspect-square w-full object-cover"
										/>
										<span
											class="absolute top-1.5 left-1.5 block max-w-[calc(100%-0.75rem)] truncate rounded-full bg-black/80 px-2 py-0.5 text-xs leading-4 font-medium text-white"
										>
											{picture.label}
										</span>
									</div>
									{#if picture.saved}
										<span class="px-1 text-xs text-muted-foreground">Already saved</span>
									{:else}
										<div class="flex items-center gap-2 pointer-coarse:min-h-11">
											<Checkbox
												id="keep-{key}"
												checked={pictureChoices.ticks[key] === true}
												onCheckedChange={(on) =>
													(pictureChoices = withPictureTick(
														review!,
														pictureChoices,
														picture,
														on === true
													))}
											/>
											<Label for="keep-{key}" class="text-xs">Keep this picture</Label>
										</div>
										{#if pictureChoices.ticks[key]}
											<div class="flex items-center gap-2 pointer-coarse:min-h-11">
												<Checkbox
													id="cover-{key}"
													checked={pictureChoices.cover === key}
													onCheckedChange={(on) =>
														(pictureChoices = withCover(pictureChoices, on === true ? key : null))}
												/>
												<Label for="cover-{key}" class="text-xs">
													{review.has_cover ? 'Use as cover instead' : 'Use as cover'}
												</Label>
											</div>
										{/if}
									{/if}
								</li>
							{/each}
						</ul>
					</section>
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
				<ChoiceOffers
					rows={choiceRows(review.choice_offers, newChoices)}
					fields={review.fields}
					busy={loading}
					onchange={(row, add) => void chooseNew(row, add)}
				/>
				{#if sourceFields.length > 0}
					<div>
						<Button
							type="button"
							variant="ghost"
							size="sm"
							class="pointer-coarse:min-h-11"
							aria-expanded={showAll}
							onclick={() => (showAll = !showAll)}
						>
							All source fields{review.unmapped.length > 0
								? ` (${review.unmapped.length} not placed)`
								: ''}
						</Button>
						{#if showAll}
							<!-- The ones not placed come first, as they are what a person most often moves. -->
							<ul class="divide-y">
								{#each sourceFields as found (`${found.provider}:${found.source_field}`)}
									<UnplacedValue
										{found}
										source={labels[found.provider] ?? found.provider}
										fields={review.fields}
										own={review.own_fields}
										ontarget={(target) => place(found.provider, found.source_field, target)}
										onadd={(label, kind) =>
											addField(found.provider, found.source_field, label, kind)}
										lookedUp={places[found.provider]?.[found.source_field]?.from ?? null}
										onplace={(from, match) =>
											chooseFor(found.provider, found.source_field, from, match)}
										onunplace={() =>
											void choosePlaces(
												found.provider,
												withoutPlace(places[found.provider] ?? {}, found.source_field)
											)}
									/>
								{/each}
							</ul>
						{/if}
					</div>
				{/if}
				{#each credits as credit (credit)}
					<p class="text-xs text-muted-foreground">{credit}</p>
				{/each}
			{/if}
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer class="flex-wrap items-center justify-between">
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
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

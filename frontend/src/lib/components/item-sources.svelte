<script lang="ts">
	import { resolve } from '$app/paths';
	import {
		ArrowRight,
		ChevronDown,
		Link as LinkIcon,
		Network,
		Unlink,
		WandSparkles,
		X
	} from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		linkItemToRecord,
		compareItemSources,
		findPossibleMatches,
		listItemSources,
		suggestItemMatches,
		takeBackSourceField,
		unlinkItemFromRecord,
		type ItemSourceLinkResponse,
		type ItemSourceResponse,
		type LookupGroupResponse,
		type CandidateResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { announceApplied } from '$lib/undo-enrichment';
	import { enrichAndAnnounce } from '$lib/enrich-item';
	import CombinedReviewDialog from '$lib/components/combined-review-dialog.svelte';
	import IconButton from '$lib/components/icon-button.svelte';
	import LinkRecordDialog from '$lib/components/link-record-dialog.svelte';
	import ConnectRelatedDialog from '$lib/components/connect-related-dialog.svelte';
	import ReviewDialog from '$lib/components/review-dialog.svelte';
	import CandidateList from '$lib/components/candidate-list.svelte';
	import { ruleOutRecord } from '$lib/rule-out';
	import * as Card from '$lib/components/ui/card/index.js';
	import * as Collapsible from '$lib/components/ui/collapsible/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { readFlag, writeFlag } from '$lib/remembered';
	import {
		actionsFor,
		canCombine,
		canSuggest,
		enrichLabel,
		fieldsToUpdate,
		gaveFields,
		linkedTo,
		relatedLabel,
		sourceSteps,
		updateLine,
		withLink,
		withoutLink,
		wordsFor
	} from '$lib/item-sources';

	// The outside sources the item's type is enriched from, and whether the item is linked to a
	// record at each, with the records the other sources are known to hold for it (#1103). It draws nothing until it knows there is a source to offer, so an item whose
	// type has none looks exactly as it did.
	let {
		nodeId,
		nodeName,
		typeSlug,
		itemVersion = null,
		reviewOnOpen = null,
		onreviewopened = () => {},
		onchanged = () => {}
	}: {
		nodeId: string;
		nodeName: string;
		/** Changes when the item's type does, to read the sources again. */
		typeSlug: string | null;
		/** Changes when the item does, as what each source gave may have changed with it. */
		itemVersion?: string | null;
		/**
		 * The source whose review to open as soon as the sources are read, for an item that was just
		 * made from a record at that source. Nothing opens for a source the item has no link to.
		 */
		reviewOnOpen?: string | null;
		/** The review was opened for `reviewOnOpen`, so the page can stop asking for it. */
		onreviewopened?: () => void;
		/** The item was filled in by a review, or put back, so it should be read again. */
		onchanged?: () => void;
	} = $props();

	let sources = $state<ItemSourceResponse[]>([]);

	// Folded away or not is the person's, remembered per device like the other sections. It opens
	// without being remembered when there is something to act on: a review asked for in the address,
	// or possible matches to judge.
	let open = $state(readFlag('section:item-sources', true));
	let animated = $state(false);
	function onOpenChange(value: boolean) {
		animated = true;
		open = value;
		writeFlag('section:item-sources', value);
	}
	function showToAct() {
		animated = true;
		open = true;
	}
	// The dialogs keep their source after they close, so they are never asked to draw one that
	// is gone.
	let dialogSource = $state<ItemSourceResponse | null>(null);
	let dialogMode = $state<'link' | 'choose'>('link');
	let dialogOpen = $state(false);
	let reviewSource = $state<ItemSourceResponse | null>(null);
	let reviewRecord = $state<string | null>(null);
	let reviewOpen = $state(false);
	let combinedOpen = $state(false);
	// The source whose linked records are offered; kept after the dialog closes.
	let relatedSource = $state<ItemSourceResponse | null>(null);
	let relatedOpen = $state(false);
	// How many fields the sources could fill in; found in the background, so the card is never held up.
	let toUpdate = $state(0);
	let unlinking = $state<string | null>(null);
	// The field being taken back, as `provider:key`.
	let takingBack = $state<string | null>(null);
	let enriching = $state(false);
	// What the sources without a link answered, once asked; asking sends them a request each, so
	// it happens only after the person links one, or on the button.
	let suggestions = $state<LookupGroupResponse[] | null>(null);
	let asking = $state(false);
	let linking = $state(false);
	const offered = $derived(
		(suggestions ?? []).filter((group) =>
			sources.some((source) => source.provider === group.provider && !linkedTo(source))
		)
	);
	const linkedLabels = $derived(sources.filter(linkedTo).map((source) => source.provider_label));

	const uid = $props.id();

	// What to do next, in the order the item needs it: with nothing linked, finding a match leads;
	// once linked, filling in does. Each says what it does, so they are not guessed apart.
	const steps = $derived(
		sourceSteps({
			linked: linkedLabels.length > 0,
			combine: canCombine(sources),
			unlinked: sources.some((source) => !linkedTo(source))
		})
	);
	const linkable = $derived(offered.filter((group) => group.records.length === 1));

	// What the sources without a link hold under the item's name. A name alone cannot settle a
	// match, so these are for the person to judge: link one, or say it is not a match.
	let possible = $state<LookupGroupResponse[] | null>(null);
	let lookingForPossible = $state(false);
	let linkingPossible = $state<string | null>(null);
	let enrichingPossible = $state<string | null>(null);
	let ruling = $state<string | null>(null);

	// Only the latest read may land, so changing the type quickly cannot show an old type's sources.
	let requestId = 0;

	$effect(() => {
		void typeSlug;
		void nodeId;
		suggestions = null;
		asking = false;
		possible = null;
	});

	$effect(() => {
		void typeSlug;
		void itemVersion;
		void load(nodeId);
	});

	async function load(id: string) {
		const mine = ++requestId;
		const result = await listItemSources({ path: { item_id: id } });
		if (mine !== requestId) return;
		// A failure only hides the card: the item page works without it.
		sources = result.data ?? [];
		void countUpdates(mine, id);
		const wanted = reviewOnOpen ? sources.find((s) => s.provider === reviewOnOpen) : undefined;
		if (wanted?.link) {
			showToAct();
			openReview(wanted, null);
			onreviewopened();
		}
	}

	async function countUpdates(mine: number, id: string) {
		toUpdate = 0;
		if (!sources.some(linkedTo)) return;
		const result = await compareItemSources({
			path: { item_id: id },
			body: { mappings: {}, new_fields: [], new_choices: [] }
		});
		if (mine !== requestId || !result.data) return;
		toUpdate = fieldsToUpdate(result.data);
	}

	function openDialog(source: ItemSourceResponse, mode: 'link' | 'choose') {
		dialogSource = source;
		dialogMode = mode;
		dialogOpen = true;
	}

	function openReview(source: ItemSourceResponse, recordId: string | null) {
		reviewSource = source;
		reviewRecord = recordId;
		reviewOpen = true;
	}

	/** A matched item is reviewed straight away; one that is not first finds its record. */
	function enrich(source: ItemSourceResponse) {
		if (source.link) openReview(source, null);
		else openDialog(source, 'choose');
	}

	function handleLinked(provider: string, link: ItemSourceLinkResponse) {
		sources = withLink(sources, provider, link);
		if (canSuggest(sources)) void suggest();
	}

	async function suggest() {
		const id = nodeId;
		asking = true;
		const result = await suggestItemMatches({ path: { item_id: id } });
		if (id !== nodeId) return;
		asking = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		suggestions = result.data;
	}

	async function findPossible() {
		const id = nodeId;
		lookingForPossible = true;
		const result = await findPossibleMatches({ path: { item_id: id }, body: { text: nodeName } });
		if (id !== nodeId) return;
		lookingForPossible = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		possible = result.data;
	}

	/** Take a judged record off the list, and the source's group with it when it was the last. */
	function withoutPossible(provider: string, externalId: string) {
		possible = (possible ?? [])
			.map((group) =>
				group.provider === provider
					? { ...group, records: group.records.filter((r) => r.external_id !== externalId) }
					: group
			)
			.filter((group) => group.failure || group.records.length > 0);
	}

	/** Link a possible match; with `enrich`, fill the item's empty fields from it at once too. */
	async function linkPossible(
		group: LookupGroupResponse,
		record: CandidateResponse,
		enrich = false
	) {
		if (enrich && enriching) return;
		const id = nodeId;
		if (enrich) enrichingPossible = record.external_id;
		else linkingPossible = record.external_id;
		const result = await linkItemToRecord({
			path: { item_id: id, provider: group.provider },
			body: { external_id: record.external_id }
		});
		linkingPossible = null;
		// Gone to another item meanwhile: the link stands, but nothing more is done here.
		if (id !== nodeId || result.error || !result.data) {
			enrichingPossible = null;
			if (id !== nodeId) return;
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		sources = withLink(sources, group.provider, result.data);
		toast.success(`Linked to ${record.title} at ${group.provider_label}`);
		// The pressed button shows the work until it is done, then the source's group goes.
		if (enrich) {
			await enrichNow(id);
			enrichingPossible = null;
		}
		possible = (possible ?? []).filter((one) => one.provider !== group.provider);
		if (canSuggest(sources)) void suggest();
	}

	async function notAMatch(group: LookupGroupResponse, record: CandidateResponse) {
		ruling = record.external_id;
		const kept = await ruleOutRecord(nodeId, group.provider, record);
		ruling = null;
		if (!kept) return;
		withoutPossible(group.provider, record.external_id);
		// The record ruled out may be what another source's record was backed by: ask again.
		if (possible?.some((one) => one.records.some((r) => r.agrees))) void findPossible();
	}

	/** Link each in turn; one that fails stays suggested, and the rest still go through. */
	async function link(groups: LookupGroupResponse[]) {
		const id = nodeId;
		linking = true;
		for (const group of groups) {
			const [record] = group.records;
			const result = await linkItemToRecord({
				path: { item_id: id, provider: group.provider },
				body: { external_id: record.external_id }
			});
			if (id !== nodeId) break;
			if (result.error || !result.data) {
				const { title, description } = networkAwareError(result);
				toast.error(title, { description });
				continue;
			}
			sources = withLink(sources, group.provider, result.data);
			toast.success(`Linked to ${record.title} at ${group.provider_label}`);
		}
		linking = false;
	}

	/** Where a person goes to see what the sources hold: all of them, or the one there is. */
	function review() {
		const linked = sources.filter(linkedTo);
		if (canCombine(sources)) combinedOpen = true;
		else if (linked.length === 1) openReview(linked[0], null);
		else if (sources.length > 0) openDialog(sources[0], 'choose');
	}

	/**
	 * Fill the item's empty fields from every source that is certain, with one click. What is not
	 * certain, or a value the item already holds, is left for the review.
	 */
	async function enrichNow(id = nodeId) {
		if (enriching) return;
		enriching = true;
		await enrichAndAnnounce(id, sources, {
			onChanged: () => id === nodeId && handleChanged(),
			onReview: review,
			shown: () => id === nodeId
		});
		enriching = false;
	}

	function handleChanged() {
		void load(nodeId);
		onchanged();
	}

	/** Clear one field of what a source gave it, leaving the rest; the toast offers the undo. */
	async function takeBack(source: ItemSourceResponse, key: string, name: string) {
		takingBack = `${source.provider}:${key}`;
		const result = await takeBackSourceField({
			path: { item_id: nodeId, provider: source.provider, target: key }
		});
		takingBack = null;
		if (result.error || !result.data) {
			const changed = result.response?.status === 409;
			toast.error(changed ? `${name} has changed since` : `Couldn't take back ${name}`, {
				description: changed
					? `It no longer holds what ${source.provider_label} gave, so it was left alone.`
					: networkAwareError(result).description
			});
			if (changed) handleChanged();
			return;
		}
		handleChanged();
		announceApplied(nodeId, 1, result.data.group_id, handleChanged, {
			title: `Took back ${name} from ${source.provider_label}`
		});
	}

	async function unlink(source: ItemSourceResponse) {
		unlinking = source.provider;
		const result = await unlinkItemFromRecord({
			path: { item_id: nodeId, provider: source.provider }
		});
		unlinking = null;
		if (result.error) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		sources = withoutLink(sources, source.provider);
		suggestions = null;
		toast.success(`Unlinked from ${source.provider_label}`);
	}
</script>

{#if sources.length > 0}
	<Card.Root data-testid="item-sources">
		<Collapsible.Root {open} {onOpenChange} class="contents">
			<Card.Header>
				<Card.Title class="font-heading">
					<Collapsible.Trigger
						aria-expanded={open}
						data-testid="item-sources-toggle"
						class="group -ml-1 flex min-w-0 items-center gap-1.5 rounded-lg px-1 py-0.5 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/30 pointer-coarse:min-h-11"
					>
						<ChevronDown
							class="size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none {open
								? ''
								: '-rotate-90'}"
						/>
						Sources
					</Collapsible.Trigger>
				</Card.Title>
				{#if !open}
					<Card.Description data-testid="item-sources-summary">
						{linkedLabels.length > 0
							? `Linked at ${linkedLabels.join(', ')}`
							: 'Not linked to a record yet'}
					</Card.Description>
				{/if}
			</Card.Header>
			<Collapsible.Content {animated} class="min-w-0">
				<Card.Content>
					<ul class="divide-y">
						{#each sources as source (source.provider)}
							{const words = $derived(wordsFor(source))}
							{const found = $derived(offered.find((group) => group.provider === source.provider))}
							<li class="flex flex-wrap items-center gap-3 py-2 first:pt-0 last:pb-0">
								<div class="min-w-0 flex-1">
									<p class="truncate text-sm font-medium">{source.provider_label}</p>
									<p class="text-xs text-muted-foreground">{words.status}</p>
									{#if gaveFields(source).length > 0}
										<div class="text-xs text-muted-foreground" data-testid="source-gave">
											Gave:
											<ul class="mt-1 flex flex-wrap gap-1.5">
												{#each gaveFields(source) as field (field.key)}
													<li
														class="inline-flex items-center gap-0.5 rounded-full border py-0.5 pr-0.5 pl-2.5"
													>
														{field.name}
														<button
															type="button"
															class="inline-flex size-5 items-center justify-center rounded-full hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50 pointer-coarse:size-8"
															aria-label="Take back {field.name} from {source.provider_label}"
															title="Take back"
															disabled={takingBack !== null}
															onclick={() => void takeBack(source, field.key, field.name)}
														>
															<X class="size-3" aria-hidden="true" />
														</button>
													</li>
												{/each}
											</ul>
										</div>
									{/if}
									{#if source.link}
										<a
											href={resolve('/sources/[provider]/[kind]/[id]', {
												provider: source.provider,
												kind: source.link.kind,
												id: source.link.external_id
											})}
											class="inline-flex items-center gap-1 text-xs font-medium underline decoration-muted-foreground/60 underline-offset-4 hover:decoration-foreground pointer-coarse:min-h-11"
											aria-label="View the record at {source.provider_label}"
										>
											View record
											<ArrowRight class="size-3" aria-hidden="true" />
										</a>
									{/if}
								</div>
								{#each actionsFor(source) as action (action)}
									{#if action === 'link'}
										<IconButton
											labelOnTouch={false}
											label={words.action}
											onclick={() => openDialog(source, 'link')}
										>
											<LinkIcon />
										</IconButton>
									{:else if action === 'enrich'}
										<IconButton
											labelOnTouch={false}
											label={enrichLabel(source)}
											onclick={() => enrich(source)}
										>
											<WandSparkles />
										</IconButton>
									{:else if action === 'related'}
										<IconButton
											labelOnTouch={false}
											label={relatedLabel(source)}
											onclick={() => {
												relatedSource = source;
												relatedOpen = true;
											}}
										>
											<Network />
										</IconButton>
									{:else}
										<IconButton
											labelOnTouch={false}
											label={words.action}
											disabled={unlinking === source.provider}
											onclick={() => void unlink(source)}
										>
											<Unlink />
										</IconButton>
									{/if}
								{/each}
								{#if found?.failure}
									<p class="basis-full text-xs text-muted-foreground">{found.failure}</p>
								{:else if found}
									<div
										class="flex basis-full flex-wrap items-center justify-between gap-2 rounded-lg bg-muted px-3 py-2"
									>
										<p class="min-w-0 flex-1 basis-40 text-sm break-words">
											Also found at {source.provider_label}: {found.records[0].title}
										</p>
										<Button
											variant="outline"
											size="sm"
											class="pointer-coarse:min-h-11"
											aria-label="Link {found.records[0].title} at {source.provider_label}"
											aria-disabled={linking}
											onclick={() => !linking && void link([found])}
										>
											<LinkIcon class="size-4" aria-hidden="true" />
											Link
										</Button>
									</div>
								{/if}
							</li>
						{/each}
					</ul>
					{#if updateLine(toUpdate)}
						<p class="mt-3 text-sm text-muted-foreground" data-testid="sources-update-line">
							{updateLine(toUpdate)}
						</p>
					{/if}
					<ul class="mt-3 space-y-2" aria-label="What to do next">
						{#each steps as step, index (step.action)}
							{const line = $derived(`${uid}-${step.action}`)}
							<li class="flex flex-wrap items-center gap-x-3 gap-y-1">
								{#if step.action === 'enrich'}
									<Button
										variant={index === 0 ? 'default' : 'outline'}
										size="sm"
										class="pointer-coarse:min-h-11"
										aria-describedby={line}
										aria-disabled={enriching || enrichingPossible !== null}
										onclick={() => !enriching && !enrichingPossible && void enrichNow()}
									>
										<WandSparkles class="size-4" aria-hidden="true" />
										{enriching ? 'Enriching…' : 'Enrich'}
									</Button>
								{:else if step.action === 'fill'}
									<Button
										variant={index === 0 ? 'default' : 'outline'}
										size="sm"
										class="pointer-coarse:min-h-11"
										aria-describedby={line}
										onclick={() => (combinedOpen = true)}
									>
										Fill in from all sources
									</Button>
								{:else}
									<Button
										variant={index === 0 ? 'default' : 'outline'}
										size="sm"
										class="pointer-coarse:min-h-11"
										aria-describedby={line}
										aria-disabled={lookingForPossible}
										onclick={() => !lookingForPossible && void findPossible()}
									>
										{lookingForPossible
											? 'Looking…'
											: possible === null
												? 'Look for possible matches'
												: 'Look again'}
									</Button>
								{/if}
								<p id={line} class="min-w-0 flex-1 basis-48 text-xs text-muted-foreground">
									{step.line}
								</p>
							</li>
						{/each}
					</ul>
					{#if canSuggest(sources)}
						<div class="mt-3 flex flex-wrap items-center gap-2">
							{#if linkable.length > 1}
								<Button
									size="sm"
									class="pointer-coarse:min-h-11"
									aria-disabled={linking}
									onclick={() => !linking && void link(linkable)}
								>
									Link all
								</Button>
							{/if}
							<p aria-live="polite" class="text-xs text-muted-foreground empty:hidden">
								{#if asking}
									Asking your other sources…
								{:else if suggestions !== null && offered.length === 0}
									Your other sources don't know this one.
								{/if}
							</p>
						</div>
					{/if}
					{#if sources.some((source) => !linkedTo(source))}
						<div class="mt-3 space-y-3 empty:hidden">
							{#if possible !== null && possible.length === 0}
								<p class="text-xs text-muted-foreground">
									Nothing at your other sources shares this name.
								</p>
							{/if}
							{#each possible ?? [] as group (group.provider)}
								<section
									aria-label="Possible matches at {group.provider_label}"
									class="space-y-1.5"
								>
									<h3 class="text-sm font-medium">
										Possible matches at {group.provider_label}
									</h3>
									{#if group.failure}
										<p class="text-xs text-muted-foreground">{group.failure}</p>
									{:else}
										<CandidateList
											records={group.records.map((record) => ({
												record,
												otherItems: record.item_ids.length,
												agrees: record.agrees
											}))}
											source={group.provider_label}
											linking={linkingPossible}
											enriching={enrichingPossible}
											{ruling}
											disabled={enriching}
											onlink={(record) => void linkPossible(group, record)}
											onlinkandenrich={(record) => void linkPossible(group, record, true)}
											onnotamatch={(record) => void notAMatch(group, record)}
										/>
									{/if}
								</section>
							{/each}
						</div>
					{/if}
				</Card.Content>
			</Collapsible.Content>
		</Collapsible.Root>
	</Card.Root>
{/if}

{#if dialogSource}
	<LinkRecordDialog
		open={dialogOpen}
		itemId={nodeId}
		itemName={nodeName}
		source={dialogSource}
		mode={dialogMode}
		linkedElsewhere={sources.some(linkedTo)}
		onOpenChange={(open) => (dialogOpen = open)}
		onLinked={handleLinked}
		onChosen={(candidate) => dialogSource && openReview(dialogSource, candidate.external_id)}
	/>
{/if}

{#if canCombine(sources)}
	<CombinedReviewDialog
		open={combinedOpen}
		itemId={nodeId}
		onOpenChange={(open) => (combinedOpen = open)}
		onChanged={handleChanged}
	/>
{/if}

{#if relatedSource?.link}
	<ConnectRelatedDialog
		open={relatedOpen}
		itemId={nodeId}
		provider={relatedSource.provider}
		kind={relatedSource.link.kind}
		externalId={relatedSource.link.external_id}
		onOpenChange={(open) => (relatedOpen = open)}
		ondone={() => onchanged()}
	/>
{/if}

{#if reviewSource}
	<ReviewDialog
		open={reviewOpen}
		itemId={nodeId}
		provider={reviewSource.provider}
		providerLabel={reviewSource.provider_label}
		recordId={reviewRecord}
		onOpenChange={(open) => (reviewOpen = open)}
		onChanged={handleChanged}
	/>
{/if}

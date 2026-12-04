<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowRight, Link as LinkIcon, Unlink, WandSparkles } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		listItemSources,
		unlinkItemFromRecord,
		type ItemSourceLinkResponse,
		type ItemSourceResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import IconButton from '$lib/components/icon-button.svelte';
	import LinkRecordDialog from '$lib/components/link-record-dialog.svelte';
	import ReviewDialog from '$lib/components/review-dialog.svelte';
	import * as Card from '$lib/components/ui/card/index.js';
	import { actionsFor, enrichLabel, withLink, withoutLink, wordsFor } from '$lib/item-sources';

	// The outside sources the item's type is enriched from, and whether the item is matched to a
	// record at each. It draws nothing until it knows there is a source to offer, so an item whose
	// type has none looks exactly as it did.
	let {
		nodeId,
		nodeName,
		typeSlug,
		reviewOnOpen = null,
		onreviewopened = () => {},
		onchanged = () => {}
	}: {
		nodeId: string;
		nodeName: string;
		/** Changes when the item's type does, to read the sources again. */
		typeSlug: string | null;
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
	// The dialogs keep their source after they close, so they are never asked to draw one that
	// is gone.
	let dialogSource = $state<ItemSourceResponse | null>(null);
	let dialogMode = $state<'link' | 'choose'>('link');
	let dialogOpen = $state(false);
	let reviewSource = $state<ItemSourceResponse | null>(null);
	let reviewRecord = $state<string | null>(null);
	let reviewOpen = $state(false);
	let unlinking = $state<string | null>(null);

	// Only the latest read may land, so changing the type quickly cannot show an old type's sources.
	let requestId = 0;

	$effect(() => {
		void typeSlug;
		void load(nodeId);
	});

	async function load(id: string) {
		const mine = ++requestId;
		const result = await listItemSources({ path: { node_id: id } });
		if (mine !== requestId) return;
		// A failure only hides the card: the item page works without it.
		sources = result.data ?? [];
		const wanted = reviewOnOpen ? sources.find((s) => s.provider === reviewOnOpen) : undefined;
		if (wanted?.link) {
			openReview(wanted, null);
			onreviewopened();
		}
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
	}

	function handleChanged() {
		void load(nodeId);
		onchanged();
	}

	async function unlink(source: ItemSourceResponse) {
		unlinking = source.provider;
		const result = await unlinkItemFromRecord({
			path: { node_id: nodeId, provider: source.provider }
		});
		unlinking = null;
		if (result.error) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		sources = withoutLink(sources, source.provider);
		toast.success(`Unlinked from ${source.provider_label}`);
	}
</script>

{#if sources.length > 0}
	<Card.Root data-testid="item-sources">
		<Card.Header>
			<Card.Title class="font-heading">Sources</Card.Title>
		</Card.Header>
		<Card.Content>
			<ul class="divide-y">
				{#each sources as source (source.provider)}
					{@const words = wordsFor(source)}
					<li class="flex items-center gap-3 py-2 first:pt-0 last:pb-0">
						<div class="min-w-0 flex-1">
							<p class="truncate text-sm font-medium">{source.provider_label}</p>
							<p class="text-xs text-muted-foreground">{words.status}</p>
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
					</li>
				{/each}
			</ul>
		</Card.Content>
	</Card.Root>
{/if}

{#if dialogSource}
	<LinkRecordDialog
		open={dialogOpen}
		itemId={nodeId}
		itemName={nodeName}
		source={dialogSource}
		mode={dialogMode}
		onOpenChange={(open) => (dialogOpen = open)}
		onLinked={handleLinked}
		onChosen={(candidate) => dialogSource && openReview(dialogSource, candidate.external_id)}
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

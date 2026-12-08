<script lang="ts">
	import { ChevronDown, ChevronUp, Pencil, X } from '@lucide/svelte';
	import { countNodeTypes, type CollectionResponse } from '$lib/api/client';
	import CollapsibleSection from '$lib/components/collapsible-section.svelte';
	import IconButton from '$lib/components/icon-button.svelte';
	import TotalsStrip from '$lib/components/totals-strip.svelte';
	import { cardQuery, changeCard, type HomeCard } from '$lib/home-cards';
	import { offlineController } from '$lib/offline.svelte';
	import type { Catalogue } from '$lib/query/fields';
	import type { Total } from '$lib/totals';

	let {
		card,
		collection,
		catalogue,
		allItems,
		canMoveUp = false,
		canMoveDown = false,
		onmove,
		onedit,
		onremove
	}: {
		card: HomeCard;
		/** The collection the card looks at; undefined when it looks at everything or it is gone. */
		collection: CollectionResponse | undefined;
		catalogue: Catalogue;
		/** How many items there are in all, for a card that looks at every item. */
		allItems: number;
		/** Whether the card has another above it, or below it, to swap places with. */
		canMoveUp?: boolean;
		canMoveDown?: boolean;
		onmove?: (by: -1 | 1) => void;
		onedit: () => void;
		onremove: () => void;
	} = $props();

	const gone = $derived(card.collection !== null && collection === undefined);
	const itemCount = $derived(card.collection === null ? allItems : (collection?.item_count ?? 0));

	// The item types among the card's items; the totals need them to offer fields.
	let typeSlugs = $state<string[]>([]);
	let seq = 0;
	$effect(() => {
		void itemCount;
		if (gone) return;
		const mine = ++seq;
		void countNodeTypes({
			query: card.collection === null ? {} : { collection: card.collection }
		}).then((result) => {
			if (mine !== seq || !result.data) return;
			typeSlugs = result.data.flatMap((t) => (t.type === null ? [] : [t.type]));
		});
	});

	const save = (next: Total[] | null) => changeCard(card.id, { measures: next ?? [] });
</script>

<CollapsibleSection id="home-card-{card.id}" title={card.title} class="gap-1">
	{#snippet actions()}
		<div class="flex shrink-0 items-center gap-1">
			{#if onmove && (canMoveUp || canMoveDown)}
				<IconButton
					label="Move {card.title} up"
					labelOnTouch={false}
					disabled={!canMoveUp || offlineController.offline}
					onclick={() => onmove(-1)}
				>
					<ChevronUp />
				</IconButton>
				<IconButton
					label="Move {card.title} down"
					labelOnTouch={false}
					disabled={!canMoveDown || offlineController.offline}
					onclick={() => onmove(1)}
				>
					<ChevronDown />
				</IconButton>
			{/if}
			<IconButton
				label="Edit {card.title}"
				labelOnTouch={false}
				aria-disabled={offlineController.offline}
				class={offlineController.offline ? 'opacity-50' : undefined}
				onclick={onedit}
			>
				<Pencil />
			</IconButton>
			<IconButton
				label="Remove {card.title} from Home"
				labelOnTouch={false}
				aria-disabled={offlineController.offline}
				class={offlineController.offline ? 'opacity-50' : undefined}
				onclick={onremove}
			>
				<X />
			</IconButton>
		</div>
	{/snippet}
	{#if gone}
		<p class="rounded-xl border border-dashed p-3 text-sm text-muted-foreground">
			This card looked at a collection that is no longer there. Edit it to look at another.
		</p>
	{:else if itemCount === 0}
		<p class="rounded-xl border border-dashed p-3 text-sm text-muted-foreground">
			Nothing here to total yet.
		</p>
	{:else}
		<TotalsStrip
			label="Totals for {card.title}"
			query={cardQuery(card)}
			chosen={card.measures}
			canReset={false}
			countAlone
			{catalogue}
			{typeSlugs}
			{itemCount}
			refreshKey="card|{card.id}|{collection?.updated_at ?? ''}"
			onsave={save}
		/>
	{/if}
</CollapsibleSection>

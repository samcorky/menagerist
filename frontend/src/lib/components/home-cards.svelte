<script lang="ts">
	import { Plus } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import type { CollectionResponse } from '$lib/api/client';
	import HomeCardView from '$lib/components/home-card.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import {
		MAX_CARD_TITLE,
		addCard,
		canMoveCard,
		cardsBlocked,
		changeCard,
		homeCards,
		moveCard,
		removeCard,
		restoreCard,
		type HomeCard
	} from '$lib/home-cards';
	import { offlineController } from '$lib/offline.svelte';
	import type { Catalogue } from '$lib/query/fields';

	let {
		catalogue,
		collections,
		allItems
	}: {
		catalogue: Catalogue;
		collections: readonly CollectionResponse[];
		allItems: number;
	} = $props();

	const cards = $derived(homeCards());
	const byId = $derived(new Map(collections.map((c) => [c.id, c])));
	const blocked = $derived(cardsBlocked(true));

	// One dialog adds a card or changes one: the card being changed, or null when adding.
	let open = $state(false);
	let editing = $state<HomeCard | null>(null);
	let title = $state('');
	let collection = $state('');
	let saving = $state(false);
	const formId = $props.id();

	function show(card: HomeCard | null) {
		editing = card;
		title = card?.title ?? '';
		collection = card?.collection ?? '';
		open = true;
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		const name = title.trim();
		if (name === '' || saving) return;
		saving = true;
		const scope = collection === '' ? null : collection;
		const outcome = editing
			? await changeCard(editing.id, { title: name, collection: scope })
			: await addCard(name, scope);
		saving = false;
		if (!outcome.ok) {
			toast.error(outcome.message);
			return;
		}
		open = false;
	}

	// The order shows at once and goes back if the server does not keep it. The moved card's
	// place is announced, since a keyboard or screen reader user cannot see it move.
	let announcement = $state('');
	async function move(card: HomeCard, by: -1 | 1) {
		const outcome = await moveCard(card.id, by);
		if (!outcome.ok) {
			toast.error(outcome.message);
			return;
		}
		const place = homeCards().findIndex((c) => c.id === card.id) + 1;
		announcement = `${card.title} moved to place ${place} of ${cards.length}`;
	}

	async function remove(card: HomeCard) {
		const index = cards.findIndex((c) => c.id === card.id);
		const outcome = await removeCard(card.id);
		if (!outcome.ok) {
			toast.error(outcome.message);
			return;
		}
		toast(`${card.title} removed from Home`, {
			action: {
				label: 'Undo',
				onClick: async () => {
					const back = await restoreCard(card, index);
					if (!back.ok) toast.error(back.message);
				}
			}
		});
	}
</script>

{#each cards as card (card.id)}
	{const ways = $derived(canMoveCard(cards, card.id))}
	<HomeCardView
		{card}
		canMoveUp={ways.up}
		canMoveDown={ways.down}
		onmove={(by) => move(card, by)}
		collection={card.collection === null ? undefined : byId.get(card.collection)}
		{catalogue}
		{allItems}
		onedit={() => show(card)}
		onremove={() => remove(card)}
	/>
{/each}

<p class="sr-only" role="status" aria-live="polite">{announcement}</p>

<div class="flex flex-wrap items-center gap-2">
	<Button
		variant="outline"
		size="sm"
		aria-disabled={blocked !== null}
		class={blocked !== null ? 'opacity-50' : undefined}
		onclick={() => (blocked !== null ? toast.error(blocked) : show(null))}
	>
		<Plus /> Add a card
	</Button>
	{#if offlineController.offline}
		<span class="text-sm text-muted-foreground">Cards can't be changed while you're offline.</span>
	{/if}
</div>

<ResponsiveDialog.Root bind:open>
	<ResponsiveDialog.Content title={editing ? 'Edit card' : 'Add a card'} size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={submit}>
			<ResponsiveDialog.Body class="space-y-4 px-1">
				<div class="space-y-1.5">
					<Label for="{formId}-title">Title</Label>
					<Input
						id="{formId}-title"
						bind:value={title}
						maxlength={MAX_CARD_TITLE}
						placeholder="Spend on films"
						required
					/>
				</div>
				<div class="space-y-1.5">
					<Label for="{formId}-scope">Looks at</Label>
					<NativeSelect.Root
						id="{formId}-scope"
						value={collection}
						onchange={(e) => (collection = e.currentTarget.value)}
					>
						<NativeSelect.Option value="">All items</NativeSelect.Option>
						{#each collections as option (option.id)}
							<NativeSelect.Option value={option.id}>{option.name}</NativeSelect.Option>
						{/each}
					</NativeSelect.Root>
				</div>
				<p class="text-sm text-muted-foreground">
					You choose the totals on the card itself, and can split any of them by item type or tag.
				</p>
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => (open = false)}>Cancel</Button>
				<Button type="submit" disabled={saving || title.trim() === ''}>
					{saving ? 'Saving…' : editing ? 'Save' : 'Add card'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

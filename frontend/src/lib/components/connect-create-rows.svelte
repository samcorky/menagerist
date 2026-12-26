<script lang="ts">
	import { Plus } from '@lucide/svelte';
	import type { CreateChoice, CreateOffer } from '$lib/connect-create';
	import { typeLook } from '$lib/item-type-look';
	import type { AppearanceType } from '$lib/type-inheritance';
	import TypeIcon from './type-icon.svelte';

	// The connect box's offer to create the item being connected to, listed after the matches.
	let {
		offer,
		types,
		divided = false,
		another = false,
		disabled = false,
		oncreate
	}: {
		offer: CreateOffer;
		types: readonly (AppearanceType & { label: string })[];
		/** Matches are listed above, so a line sets the offer apart from them. */
		divided?: boolean;
		/** An item already has the name, so this would be a second one. */
		another?: boolean;
		disabled?: boolean;
		oncreate: (choice: CreateChoice) => void;
	} = $props();
</script>

<li class={['px-2 pt-1 pb-1 text-xs text-muted-foreground', divided && 'mt-1 border-t pt-2']}>
	{another ? 'Create another' : 'Create'} “{offer.name}”
</li>
{#each offer.choices as choice (choice.type ?? '')}
	{const look = $derived(typeLook(choice.type, types))}
	<li>
		<button
			type="button"
			{disabled}
			class="flex w-full items-center gap-2 rounded px-2 py-2.5 text-left text-sm hover:bg-accent disabled:opacity-50 sm:py-1.5"
			onmousedown={(e) => e.preventDefault()}
			onclick={() => oncreate(choice)}
		>
			<Plus class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
			{#if look}
				<TypeIcon icon={look.icon} colour={look.colour} />
			{/if}
			<span class="min-w-0 truncate">
				<span class="sr-only">Create “{offer.name}” </span>{choice.label
					? `as ${choice.label}`
					: 'with no type'}
			</span>
		</button>
	</li>
{/each}

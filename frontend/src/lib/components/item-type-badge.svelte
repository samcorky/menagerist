<script lang="ts">
	import { Badge } from '$lib/components/ui/badge/index.js';
	import type { TypeLook } from '$lib/item-type-look';
	import { cn } from '$lib/utils.js';
	import TypeIcon from './type-icon.svelte';

	// An item's type wherever items are listed: its icon in its colour, and its name. The name is
	// always there for a screen reader, so the colour is never the only clue.
	let {
		look,
		compact = false,
		class: className
	}: {
		look: TypeLook | null;
		/** On a phone, only the icon shows; the name stays for a screen reader. */
		compact?: boolean;
		class?: string;
	} = $props();
</script>

{#if look}
	<Badge
		variant="secondary"
		data-testid="item-type-badge"
		class={cn('max-w-full min-w-0 shrink-0 gap-1', className)}
		title={look.parentLabel ? `${look.parentLabel} › ${look.label}` : look.label}
	>
		<TypeIcon icon={look.icon} colour={look.colour} class="text-sm" />
		<span class={cn('truncate', compact && 'max-sm:sr-only')}>{look.label}</span>
		{#if look.parentLabel}
			<span class="sr-only">, a subtype of {look.parentLabel}</span>
		{/if}
	</Badge>
{/if}

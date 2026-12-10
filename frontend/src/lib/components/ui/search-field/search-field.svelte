<script lang="ts">
	import { X } from '@lucide/svelte';
	import * as InputGroup from '$lib/components/ui/input-group/index.js';
	import { cn } from '$lib/utils.js';
	import type { HTMLInputAttributes } from 'svelte/elements';

	// The app's search box: the themed input group with its own Clear button, in place of the
	// browser's blue one. `class` styles the box (its width and place in a row); everything else,
	// such as `placeholder`, `aria-label` and `id`, goes to the input.
	let {
		ref = $bindable(null),
		value = $bindable(''),
		class: className,
		clearLabel = 'Clear search',
		...restProps
	}: Omit<HTMLInputAttributes, 'type' | 'class' | 'files'> & {
		ref?: HTMLInputElement | null;
		class?: string;
		/** The Clear button's accessible name. */
		clearLabel?: string;
	} = $props();
</script>

<InputGroup.Root class={cn('pointer-coarse:h-11', className)}>
	<InputGroup.Input
		bind:ref
		bind:value
		type="search"
		autocomplete="off"
		class="pointer-coarse:h-11 [&::-webkit-search-cancel-button]:appearance-none"
		{...restProps}
	/>
	{#if value}
		<InputGroup.Addon align="inline-end">
			<!-- mousedown would take focus from the field; clearing leaves the person typing there -->
			<InputGroup.Button
				size="icon-xs"
				aria-label={clearLabel}
				class="pointer-coarse:size-9"
				onmousedown={(event: MouseEvent) => event.preventDefault()}
				onclick={() => {
					value = '';
					ref?.focus();
				}}
			>
				<X class="size-4" />
			</InputGroup.Button>
		</InputGroup.Addon>
	{/if}
</InputGroup.Root>

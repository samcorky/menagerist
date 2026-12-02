<script lang="ts">
	import { Command as CommandPrimitive } from 'bits-ui';
	import * as InputGroup from '$lib/components/ui/input-group/index.js';
	import SearchIcon from '@lucide/svelte/icons/search';
	import { cn } from '$lib/utils.js';
	import type { Snippet } from 'svelte';

	let {
		ref = $bindable(null),
		class: className,
		value = $bindable(''),
		wrapperClass,
		end,
		...restProps
	}: CommandPrimitive.InputProps & { wrapperClass?: string; end?: Snippet } = $props();
</script>

<div data-slot="command-input-wrapper" class={cn('p-1 pb-0', wrapperClass)}>
	<InputGroup.Root class="bg-input/50 pointer-coarse:h-11!">
		<CommandPrimitive.Input
			{value}
			data-slot="command-input"
			class={cn(
				'w-full text-base outline-hidden disabled:cursor-not-allowed disabled:opacity-50 md:text-sm',
				className
			)}
			{...restProps}
		>
			{#snippet child({ props })}
				<InputGroup.Input {...props} bind:value bind:ref />
			{/snippet}
		</CommandPrimitive.Input>
		<InputGroup.Addon>
			<SearchIcon class="size-4 shrink-0 opacity-50" />
		</InputGroup.Addon>
		{#if end}
			<InputGroup.Addon align="inline-end">
				{@render end()}
			</InputGroup.Addon>
		{/if}
	</InputGroup.Root>
</div>

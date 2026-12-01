<script lang="ts">
	import type { HTMLAttributes } from 'svelte/elements';
	import { cn } from '$lib/utils.js';

	// The actions (and any small print) of a `pinned` dialog, kept at its bottom, in view,
	// while the body above scrolls. Buttons sit at the end; add `justify-between` to share
	// the row with text at the start.
	let { class: className, children, ...restProps }: HTMLAttributes<HTMLDivElement> = $props();
</script>

<div
	data-slot="responsive-dialog-footer"
	class={cn('mt-4 flex shrink-0 items-end justify-end gap-2', className)}
	{...restProps}
>
	{@render children?.()}
</div>

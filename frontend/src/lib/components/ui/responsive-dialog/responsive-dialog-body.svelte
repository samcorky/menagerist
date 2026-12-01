<script lang="ts">
	import type { HTMLAttributes } from 'svelte/elements';
	import { cn } from '$lib/utils.js';

	// The part of a `pinned` dialog that scrolls: what is between its heading and its footer.
	let { class: className, children, ...restProps }: HTMLAttributes<HTMLDivElement> = $props();
</script>

<div
	data-slot="responsive-dialog-body"
	class={cn('mt-4 min-h-24 flex-1 overflow-y-auto', className)}
	{...restProps}
>
	{@render children?.()}
</div>

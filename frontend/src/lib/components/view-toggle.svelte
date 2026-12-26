<script lang="ts">
	import { CalendarDays, LayoutGrid, List, MapIcon } from '@lucide/svelte';
	import type { ViewMode } from '$lib/view-mode';

	// The choice of list, grid, map or timeline, on the pages that list items.
	let {
		mode,
		maps,
		onchange
	}: {
		mode: ViewMode;
		/** Whether maps can be shown at all. */
		maps: boolean;
		onchange: (mode: ViewMode) => void;
	} = $props();

	const choices = $derived(
		[
			{ mode: 'list' as const, label: 'List view', icon: List },
			{ mode: 'grid' as const, label: 'Grid view', icon: LayoutGrid },
			{ mode: 'map' as const, label: 'Map view', icon: MapIcon },
			{ mode: 'timeline' as const, label: 'Timeline view', icon: CalendarDays }
		].filter((choice) => maps || choice.mode !== 'map')
	);
</script>

<div class="flex items-center gap-1 pointer-coarse:gap-2">
	{#each choices as choice (choice.mode)}
		<button
			type="button"
			onclick={() => onchange(choice.mode)}
			class="relative rounded-md p-1.5 transition-colors after:absolute after:-inset-1.5 after:content-[''] pointer-coarse:p-2.5 {mode ===
			choice.mode
				? 'bg-muted text-foreground'
				: 'text-muted-foreground hover:text-foreground'}"
			aria-label={choice.label}
			aria-pressed={mode === choice.mode}
		>
			<choice.icon class="size-4" />
		</button>
	{/each}
</div>

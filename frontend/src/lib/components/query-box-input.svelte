<script lang="ts">
	import { Input } from '$lib/components/ui/input/index.js';
	import type { Value } from '$lib/query/types';

	let {
		value,
		label,
		onchange
	}: {
		value: unknown;
		label: string;
		onchange: (value: Value) => void;
	} = $props();

	const EDGES = ['south', 'north', 'west', 'east'] as const;
	const given = $derived(
		(typeof value === 'object' && value !== null ? value : {}) as Record<string, number>
	);

	function set(edge: string, text: string) {
		const next: Record<string, number> = { ...given };
		if (text === '') delete next[edge];
		else next[edge] = Number(text);
		onchange(next as Value);
	}
</script>

<div class="grid grid-cols-2 gap-2 sm:grid-cols-4">
	{#each EDGES as edge (edge)}
		<label class="flex flex-col gap-1 text-xs text-muted-foreground capitalize">
			{edge}
			<Input
				type="number"
				step="any"
				class="h-9"
				aria-label="{label}, {edge}"
				value={given[edge] ?? ''}
				oninput={(e) => set(edge, e.currentTarget.value)}
			/>
		</label>
	{/each}
</div>

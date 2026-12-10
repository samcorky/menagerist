<script lang="ts">
	import type { ResolvedName, Way } from '$lib/linked-names';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';

	// How the item a name goes to could be connected to the item the name is on: one way is a
	// button, several are a choice. Nothing is connected until the person picks.
	let { name, found }: { name: string; found: ResolvedName } = $props();

	let connecting = $state(false);

	async function connect(way: Way) {
		if (connecting) return;
		connecting = true;
		await found.connect(way);
		connecting = false;
	}
</script>

{#if found.ways.length === 1}
	<button
		type="button"
		data-testid="connect-name"
		disabled={connecting}
		aria-label="Connect {name} as {found.ways[0].label}"
		class="ml-1 rounded-sm text-xs text-muted-foreground underline underline-offset-4 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
		onclick={() => connect(found.ways[0])}
	>
		Connect: {found.ways[0].label}
	</button>
{:else if found.ways.length > 1}
	<NativeSelect
		size="sm"
		data-testid="connect-name"
		class="ml-1 align-middle"
		disabled={connecting}
		aria-label="Connect {name} as"
		value=""
		onchange={(event) => {
			const way = found.ways.find((w) => w.key === event.currentTarget.value);
			event.currentTarget.value = '';
			if (way) void connect(way);
		}}
	>
		<NativeSelectOption value="">Connect as…</NativeSelectOption>
		{#each found.ways as way (way.key)}
			<NativeSelectOption value={way.key}>{way.label}</NativeSelectOption>
		{/each}
	</NativeSelect>
{/if}

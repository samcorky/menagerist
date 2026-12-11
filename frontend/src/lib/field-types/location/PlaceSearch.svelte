<script lang="ts">
	import Search from '@lucide/svelte/icons/search';
	import type { PlaceResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { findPlaces } from './lookup';

	let {
		label,
		onpick
	}: {
		/** The accessible name of the box. */
		label: string;
		onpick: (place: PlaceResponse) => void;
	} = $props();

	let text = $state('');
	let finding = $state(false);
	let found = $state<PlaceResponse[]>([]);
	let status = $state('');

	// Only when asked, never while typing: the words leave the server for another service.
	async function find() {
		if (!text.trim() || finding) return;
		finding = true;
		status = '';
		found = [];
		const answer = await findPlaces(text);
		finding = false;
		if (typeof answer === 'string') status = answer;
		else if (answer.length === 0) status = 'No places found. Try other words.';
		else found = answer;
	}

	function pick(place: PlaceResponse) {
		found = [];
		text = '';
		onpick(place);
	}
</script>

<div class="flex min-w-0 basis-full flex-col gap-2">
	<div class="flex gap-2">
		<Input
			type="search"
			class="min-w-0 flex-1"
			placeholder="Town, address or place name"
			aria-label={label}
			value={text}
			oninput={(e) => (text = e.currentTarget.value)}
			onkeydown={(e) => {
				if (e.key !== 'Enter') return;
				// Enter searches; it must not save the form around it.
				e.preventDefault();
				void find();
			}}
		/>
		<Button
			type="button"
			variant="outline"
			class="pointer-coarse:h-11"
			disabled={finding || !text.trim()}
			onclick={find}
		>
			<Search aria-hidden="true" />
			{finding ? 'Searching…' : 'Find'}
		</Button>
	</div>
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{status}</p>
	{#if found.length}
		<ul class="flex flex-col rounded-md border" aria-label="Places found">
			{#each found as place (`${place.lat},${place.lon},${place.label}`)}
				<li class="border-b last:border-b-0">
					<button
						type="button"
						class="w-full px-3 py-2 text-left text-sm hover:bg-muted pointer-coarse:min-h-11"
						onclick={() => pick(place)}
					>
						{place.label}
					</button>
				</li>
			{/each}
		</ul>
		<p class="text-xs text-muted-foreground">Place data © OpenStreetMap contributors</p>
	{/if}
</div>

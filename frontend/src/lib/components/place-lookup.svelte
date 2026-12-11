<script lang="ts">
	import MapPinned from '@lucide/svelte/icons/map-pinned';
	import type { PlaceResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { findPlaces } from '$lib/field-types/location/lookup';
	import { addressLookup } from '$lib/field-types/location/map-source';

	// A place a source only names: looked up when asked, and nothing is used until the person
	// picks a match. Once one is picked it says what was looked up, and can be taken back.
	let {
		name,
		from = null,
		onchoose,
		onclear
	}: {
		/** The words to look up. */
		name: string;
		/** The name the chosen match was looked up from, once there is one. */
		from?: string | null;
		onchoose: (place: PlaceResponse) => void;
		onclear: () => void;
	} = $props();

	let on = $state(false);
	let finding = $state(false);
	let found = $state<PlaceResponse[]>([]);
	let status = $state('');
	void addressLookup().then((answer) => (on = answer));

	async function find() {
		finding = true;
		status = '';
		const answer = await findPlaces(name);
		finding = false;
		if (typeof answer === 'string') status = answer;
		else if (answer.length === 0) status = 'No places found.';
		else found = answer;
	}

	function pick(place: PlaceResponse) {
		found = [];
		onchoose(place);
	}
</script>

{#if from !== null}
	<p class="text-xs text-muted-foreground">
		Looked up from “{from}”
		<Button
			type="button"
			variant="link"
			size="sm"
			class="h-auto p-0 text-xs pointer-coarse:min-h-11"
			aria-label="Remove the place looked up from {from}"
			onclick={onclear}
		>
			Remove
		</Button>
	</p>
{:else if on && name}
	<div class="mt-1 space-y-1">
		<Button
			type="button"
			variant="outline"
			size="sm"
			class="pointer-coarse:min-h-11"
			disabled={finding}
			onclick={find}
		>
			<MapPinned aria-hidden="true" />
			{finding ? 'Searching…' : 'Find on map'}
		</Button>
		<p class="text-xs text-muted-foreground empty:hidden" role="status">{status}</p>
		{#if found.length}
			<ul class="flex flex-col rounded-md border" aria-label="Places found for {name}">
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
{/if}

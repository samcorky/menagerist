<script lang="ts">
	import type { AreaResponse } from '$lib/api/client';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import AreaDrawer from '$lib/field-types/location/AreaDrawer.svelte';
	import AreaRename from '$lib/field-types/location/AreaRename.svelte';
	import { areaLookup, mapSource } from '$lib/field-types/location/map-source';
	import type { MapTilesResponse } from '$lib/api/client';
	import { isAreaValue } from '$lib/query/place';
	import type { Value } from '$lib/query/types';
	import { savedAreas } from '$lib/saved-areas.svelte';

	// An area is one already saved, one drawn on a map, or one looked up by name and saved on
	// being picked.
	// A lookup is only ever sent when the person asks for it.
	let {
		value,
		label,
		onchange
	}: {
		value: unknown;
		label: string;
		onchange: (value: Value | undefined) => void;
	} = $props();

	let lookup = $state(false);
	let text = $state('');
	let finding = $state(false);
	let found = $state<AreaResponse[]>([]);
	let status = $state('');
	let asking = $state(false);
	let removing = $state(false);
	let drawing = $state(false);
	let renaming = $state(false);
	// Null where an administrator has turned maps off, which leaves nothing to draw on.
	let tiles = $state.raw<MapTilesResponse | null>(null);
	void mapSource().then((found) => (tiles = found));
	void areaLookup().then((answer) => (lookup = answer));
	void savedAreas.load();

	const chosen = $derived(isAreaValue(value) ? value.area : '');
	const name = $derived(chosen ? savedAreas.nameOf(chosen) : undefined);

	async function find() {
		if (!text.trim() || finding) return;
		finding = true;
		status = '';
		found = [];
		const answer = await savedAreas.find(text.trim());
		finding = false;
		if (typeof answer === 'string') status = answer;
		else if (answer.length === 0) status = 'No areas found.';
		else found = answer;
	}

	async function pick(area: AreaResponse) {
		const kept = await savedAreas.keep(area);
		if (typeof kept === 'string') {
			status = kept;
			return;
		}
		found = [];
		text = '';
		onchange({ area: kept.id });
	}

	async function remove() {
		removing = true;
		const done = await savedAreas.remove(chosen);
		removing = false;
		asking = false;
		if (done) onchange(undefined);
		else status = 'That area could not be deleted.';
	}
</script>

<div class="flex w-full min-w-0 flex-col gap-2" role="group" aria-label={label}>
	{#if savedAreas.areas?.length || chosen}
		<div class="flex items-center gap-2">
			<NativeSelect.Root
				class="h-9"
				aria-label="{label}, saved area"
				value={chosen}
				onchange={(e) =>
					onchange(e.currentTarget.value ? { area: e.currentTarget.value } : undefined)}
			>
				<NativeSelect.Option value="">Choose a saved area</NativeSelect.Option>
				{#if chosen && !savedAreas.areas?.some((area) => area.id === chosen)}
					<NativeSelect.Option value={chosen}>
						{name === null ? 'A deleted area' : 'Loading…'}
					</NativeSelect.Option>
				{/if}
				{#each savedAreas.areas ?? [] as area (area.id)}
					<NativeSelect.Option value={area.id}>{area.name}</NativeSelect.Option>
				{/each}
			</NativeSelect.Root>
			{#if name}
				<Button
					type="button"
					variant="link"
					size="sm"
					class="h-auto shrink-0 p-0 text-xs pointer-coarse:min-h-11"
					aria-label="Rename the saved area {name}"
					onclick={() => (renaming = true)}
				>
					Rename
				</Button>
				<Button
					type="button"
					variant="link"
					size="sm"
					class="h-auto shrink-0 p-0 text-xs pointer-coarse:min-h-11"
					aria-label="Delete the saved area {name}"
					onclick={() => (asking = true)}
				>
					Delete
				</Button>
			{/if}
		</div>
	{/if}
	{#if lookup}
		<div class="flex items-center gap-2">
			<Input
				class="h-9"
				aria-label="{label}, find an area by name"
				placeholder="Find an area, e.g. New Forest"
				bind:value={text}
				onkeydown={(e) => {
					if (e.key !== 'Enter') return;
					e.preventDefault();
					void find();
				}}
			/>
			<Button
				type="button"
				variant="outline"
				size="sm"
				class="shrink-0 pointer-coarse:min-h-11"
				disabled={finding || !text.trim()}
				onclick={find}
			>
				{finding ? 'Searching…' : 'Find'}
			</Button>
		</div>
		{#if found.length}
			<ul class="flex flex-col rounded-md border" aria-label="Areas found">
				{#each found as area, index (index)}
					<li class="border-b last:border-b-0">
						<button
							type="button"
							class="w-full px-3 py-2 text-left text-sm hover:bg-muted pointer-coarse:min-h-11"
							onclick={() => pick(area)}
						>
							{area.label}
						</button>
					</li>
				{/each}
			</ul>
			<p class="text-xs text-muted-foreground">Place data © OpenStreetMap contributors</p>
		{/if}
	{:else if savedAreas.areas?.length === 0 && !chosen && !tiles}
		<p class="text-sm text-muted-foreground">
			No saved areas. An administrator can turn on maps, or looking areas up by name, in Settings.
		</p>
	{/if}
	{#if tiles}
		<Button
			type="button"
			variant="outline"
			size="sm"
			class="self-start pointer-coarse:min-h-11"
			onclick={() => (drawing = true)}
		>
			Draw an area
		</Button>
	{/if}
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{status}</p>
</div>

{#if tiles}
	<ResponsiveDialog.Root bind:open={drawing}>
		<ResponsiveDialog.Content title="Draw an area" size="xl" pinned>
			<AreaDrawer
				{tiles}
				oncancel={() => (drawing = false)}
				onsaved={(id) => {
					drawing = false;
					onchange({ area: id });
				}}
			/>
		</ResponsiveDialog.Content>
	</ResponsiveDialog.Root>
{/if}

<ResponsiveDialog.Root bind:open={renaming}>
	<ResponsiveDialog.Content title="Rename area" size="md">
		<AreaRename id={chosen} current={name ?? ''} ondone={() => (renaming = false)} />
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

<ConfirmDialog
	open={asking}
	title="Delete saved area?"
	description="Searches and smart collections that use it will match nothing."
	confirmLabel="Delete"
	busy={removing}
	onOpenChange={(open) => (asking = open)}
	onConfirm={remove}
/>

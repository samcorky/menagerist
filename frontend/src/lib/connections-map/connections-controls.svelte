<script lang="ts">
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { X } from '@lucide/svelte';
	import QueryItemPicker from '$lib/components/query-item-picker.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { familyLabel, inFamilyOrder } from '$lib/edge-types';
	import type { ExploreShown } from '$lib/explore';
	import { MAX_STEPS, readSteps, stepsLabel } from './words';

	// Where the connections map starts, how far it goes and which connections it follows, all kept
	// in the address.
	let { shown }: { shown: ExploreShown } = $props();

	const start = $derived(page.url.searchParams.get('start'));
	const steps = $derived(readSteps(page.url.searchParams.get('steps')));
	const relationship = $derived(page.url.searchParams.get('connection'));
	const relationships = $derived(shown.connections.relationships ?? []);

	// Untracked, or a failed read would be tried again at once, and for ever.
	$effect(() => {
		const id = start;
		untrack(() => {
			void shown.connections.loadRelationships();
			if (id) void shown.connections.resolveItems([id]);
		});
	});
</script>

<!-- Laid out with the filters, in one row where there is room. -->
<div class="contents">
	<QueryItemPicker
		itemId={start ?? undefined}
		label="Start from"
		view={{
			catalogue: shown.catalogue,
			itemName: shown.connections.itemName,
			searchItems: (text) => shown.connections.searchItems(text),
			rememberItem: (item) => shown.connections.rememberItem(item)
		}}
		onpick={(id) => shown.setParams({ start: id }, false)}
	/>
	{#if start}
		<Button
			variant="ghost"
			class="pointer-coarse:h-11"
			onclick={() => shown.setParams({ start: '', steps: '' }, false)}
		>
			<X aria-hidden="true" />
			Clear start
		</Button>
		<NativeSelect.Root
			aria-label="How far to go"
			class="pointer-coarse:h-11"
			value={String(steps)}
			onchange={(event) => shown.setParams({ steps: event.currentTarget.value })}
		>
			{#each { length: MAX_STEPS }, index (index)}
				<NativeSelect.Option value={String(index + 1)}>{stepsLabel(index + 1)}</NativeSelect.Option>
			{/each}
		</NativeSelect.Root>
	{/if}
	<NativeSelect.Root
		aria-label="Connection type"
		class="pointer-coarse:h-11"
		value={relationship ?? ''}
		onchange={(event) => shown.setParams({ connection: event.currentTarget.value })}
	>
		<NativeSelect.Option value="">All connections</NativeSelect.Option>
		{#each inFamilyOrder(relationships) as type (type.slug)}
			<NativeSelect.Option value={type.slug}>
				{familyLabel(type, relationships)}
			</NativeSelect.Option>
		{/each}
	</NativeSelect.Root>
</div>

<script lang="ts">
	import Copy from '@lucide/svelte/icons/copy';
	import MapIcon from '@lucide/svelte/icons/map';
	import MapPin from '@lucide/svelte/icons/map-pin';
	import { toast } from 'svelte-sonner';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { copyText } from '$lib/clipboard';
	import { preferences } from '$lib/preferences.svelte';
	import { readPropMeta } from '$lib/schema-meta';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { areaOf, blurPlace, locationText, pointOf, precisionOf } from './format';
	import { mapSource } from './map-source';
	import { mapApp, mapLink } from './maps';
	import PlaceMap from './PlaceMap.svelte';

	// `roomy` is a place with space for a map, such as an item's own page; not a table cell.
	let {
		value,
		prop,
		roomy = false
	}: { value: unknown; prop: JsonSchemaProperty; roomy?: boolean } = $props();

	const display = $derived(readPropMeta(prop).display);
	const inline = $derived(roomy && readPropMeta(prop).map !== 'button');
	let looking = $state(false);
	// A reduced place is blurred first, so nothing below can show or link the exact one.
	const shown = $derived(blurPlace(value, precisionOf(readPropMeta(prop).precision)));
	const coordinates = $derived(locationText(shown, 'coordinates'));
	const place = $derived(locationText(shown, 'label'));
	const point = $derived(pointOf(shown));
	// A reduced place has lost its outline with its name.
	const area = $derived(areaOf(shown));
	const app = $derived(mapApp(preferences.value('maps.map_app')));
	const href = $derived(point && mapLink(point, app, place === coordinates ? '' : place));

	async function copy() {
		if (await copyText(coordinates)) toast.success('Position copied');
		else toast.error('The position could not be copied');
	}
</script>

<div class="min-w-0 space-y-1">
	{#if display === 'coordinates'}
		<span class="block">{coordinates || '-'}</span>
	{:else}
		<span class="block [overflow-wrap:anywhere]">{place || '-'}</span>
		{#if display !== 'label' && place !== coordinates}
			<span class="block text-xs text-muted-foreground">{coordinates}</span>
		{/if}
	{/if}
	{#if href}
		<!-- A table cell has room for icons only. -->
		<div class="flex flex-wrap {roomy ? 'gap-2' : 'gap-1'}">
			{#if !inline}
				{#await mapSource() then tiles}
					{#if tiles}
						<Button
							type="button"
							variant="outline"
							size={roomy ? 'sm' : 'icon'}
							class={roomy ? 'pointer-coarse:h-11' : 'pointer-coarse:size-11'}
							aria-label={roomy ? undefined : 'Show map'}
							title={roomy ? undefined : 'Show map'}
							onclick={() => (looking = true)}
						>
							<MapIcon aria-hidden="true" />
							{roomy ? 'Show map' : ''}
						</Button>
					{/if}
				{/await}
			{/if}
			<!-- eslint-disable svelte/no-navigation-without-resolve -- another site or the device's map app -->
			<Button
				{href}
				variant="outline"
				size={roomy ? 'sm' : 'icon'}
				class={roomy ? 'pointer-coarse:h-11' : 'pointer-coarse:size-11'}
				aria-label={roomy ? undefined : 'Open in maps'}
				title={roomy ? undefined : 'Open in maps'}
				target={app === 'device' ? undefined : '_blank'}
				rel="noopener noreferrer"
			>
				<MapPin aria-hidden="true" />
				{roomy ? 'Open in maps' : ''}
			</Button>
			<!-- eslint-enable svelte/no-navigation-without-resolve -->
			<Button
				type="button"
				variant="ghost"
				size={roomy ? 'sm' : 'icon'}
				class={roomy ? 'pointer-coarse:h-11' : 'pointer-coarse:size-11'}
				aria-label={roomy ? undefined : 'Copy'}
				title={roomy ? undefined : 'Copy'}
				onclick={copy}
			>
				<Copy aria-hidden="true" />
				{roomy ? 'Copy' : ''}
			</Button>
		</div>
	{/if}
	{#if inline && point}
		{#await mapSource() then tiles}
			{#if tiles}
				<PlaceMap {tiles} {point} {area} label="Map of {place || coordinates}" />
			{/if}
		{/await}
	{/if}
</div>
{#if !inline && point}
	<ResponsiveDialog.Root bind:open={looking}>
		<ResponsiveDialog.Content title={place || coordinates} size="lg">
			<div class="mt-4">
				{#await mapSource() then tiles}
					{#if tiles}
						<PlaceMap {tiles} {point} {area} label="Map of {place || coordinates}" />
					{/if}
				{/await}
			</div>
		</ResponsiveDialog.Content>
	</ResponsiveDialog.Root>
{/if}

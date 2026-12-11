<script lang="ts">
	import Copy from '@lucide/svelte/icons/copy';
	import MapPin from '@lucide/svelte/icons/map-pin';
	import { toast } from 'svelte-sonner';
	import { Button } from '$lib/components/ui/button/index.js';
	import { copyText } from '$lib/clipboard';
	import { preferences } from '$lib/preferences.svelte';
	import { readPropMeta } from '$lib/schema-meta';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { locationText, pointOf } from './format';
	import { mapApp, mapLink } from './maps';

	let { value, prop }: { value: unknown; prop: JsonSchemaProperty } = $props();

	const display = $derived(readPropMeta(prop).display);
	const coordinates = $derived(locationText(value, 'coordinates'));
	const place = $derived(locationText(value, 'label'));
	const point = $derived(pointOf(value));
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
		<div class="flex flex-wrap gap-2">
			<!-- eslint-disable svelte/no-navigation-without-resolve -- another site or the device's map app -->
			<Button
				{href}
				variant="outline"
				size="sm"
				class="pointer-coarse:h-11"
				target={app === 'device' ? undefined : '_blank'}
				rel="noopener noreferrer"
			>
				<MapPin aria-hidden="true" />
				Open in maps
			</Button>
			<!-- eslint-enable svelte/no-navigation-without-resolve -->
			<Button type="button" variant="ghost" size="sm" class="pointer-coarse:h-11" onclick={copy}>
				<Copy aria-hidden="true" />
				Copy
			</Button>
		</div>
	{/if}
</div>

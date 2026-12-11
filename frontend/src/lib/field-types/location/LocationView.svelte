<script lang="ts">
	import { readPropMeta } from '$lib/schema-meta';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { locationText } from './format';

	let { value, prop }: { value: unknown; prop: JsonSchemaProperty } = $props();

	const display = $derived(readPropMeta(prop).display);
	const coordinates = $derived(locationText(value, 'coordinates'));
	const place = $derived(locationText(value, 'label'));
</script>

{#if display === 'coordinates'}
	<span>{coordinates || '-'}</span>
{:else if display === 'label' || place === coordinates}
	<span class="[overflow-wrap:anywhere]">{place || '-'}</span>
{:else}
	<span class="min-w-0">
		<span class="[overflow-wrap:anywhere]">{place}</span>
		<span class="block text-xs text-muted-foreground">{coordinates}</span>
	</span>
{/if}

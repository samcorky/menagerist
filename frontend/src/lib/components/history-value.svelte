<script lang="ts">
	import { coreForProp } from '$lib/field-types';
	import { fitsField } from '$lib/item-history';
	import type { JsonSchemaProperty } from '$lib/schema-types';

	// One recorded value, drawn as its field type draws it on a card (stars for a rating, a
	// badge for a choice), or in words where it has no drawing of its own or nothing to draw.
	let { text, value, prop }: { text: string; value: unknown; prop?: JsonSchemaProperty } = $props();

	const Widget = $derived(
		prop && prop.type !== 'boolean' && fitsField(value, prop)
			? coreForProp(prop)?.SummaryWidget
			: undefined
	);
</script>

{#if Widget && prop}
	<span class="inline-flex align-middle"><Widget {value} {prop} size="sm" /></span>
{:else}
	{text}
{/if}

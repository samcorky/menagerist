<script lang="ts">
	import type { ComputedValueResponse } from '$lib/api/client';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { getCore } from '../core';

	// `value` is what the server worked out, not a stored value: `{ type, value, currency }`.
	let { value, prop, roomy }: { value: unknown; prop: JsonSchemaProperty; roomy?: boolean } =
		$props();

	let computed = $derived(value as ComputedValueResponse);
	// The kinds a value comes in are named as the field kinds that show them.
	let Widget = $derived(getCore(computed.type)?.ViewWidget);
	let shown = $derived(
		computed.type === 'money'
			? { value: computed.value, currency: computed.currency }
			: computed.value
	);
</script>

{#if Widget}
	<Widget value={shown} {prop} {roomy} />
{:else}
	<span>{String(computed.value)}</span>
{/if}
{#if computed.approximate}
	<span
		class="ml-1 text-xs text-muted-foreground"
		title="Worked out from a date that is only partly written"
	>
		(approx.)
	</span>
{/if}

<script lang="ts">
	import { Input } from '$lib/components/ui/input/index.js';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { roundCoordinate } from './format';

	let {
		value,
		onChange,
		ariaLabel,
		prop: _prop
	}: {
		value: unknown;
		onChange: (v: unknown) => void;
		ariaLabel: string;
		prop: JsonSchemaProperty;
	} = $props();

	let current = $derived(
		typeof value === 'object' && value !== null && !Array.isArray(value)
			? (value as Record<string, string>)
			: {}
	);

	function change(part: 'lat' | 'lon' | 'label', text: string) {
		const next: Record<string, string> = { ...current, [part]: text };
		// Where a point came from, and how sure it was, no longer holds once it is moved by hand.
		if (part !== 'label') {
			delete next.source;
			delete next.accuracy_m;
		}
		// Nothing typed at all is no location, not an incomplete one.
		onChange(next.lat || next.lon || next.label ? next : {});
	}

	/** On leaving a coordinate, keep it to the places a location holds. */
	function settle(part: 'lat' | 'lon') {
		const text = current[part];
		if (!text) return;
		const rounded = String(roundCoordinate(Number(text)));
		if (rounded !== 'NaN' && rounded !== text) change(part, rounded);
	}

	const text = (e: Event) => (e.target as HTMLInputElement).value;
</script>

<div class="grid min-w-0 flex-1 grid-cols-2 gap-2">
	{#each [['lat', 'Latitude'], ['lon', 'Longitude']] as const as [part, name] (part)}
		<Input
			type="number"
			step="any"
			value={current[part] ?? ''}
			oninput={(e) => change(part, text(e))}
			onchange={() => settle(part)}
			placeholder={name}
			aria-label="{ariaLabel} {name.toLowerCase()}"
		/>
	{/each}
	<Input
		value={current.label ?? ''}
		oninput={(e) => change('label', text(e))}
		class="col-span-2"
		placeholder="Place name or address (optional)"
		aria-label="{ariaLabel} place"
	/>
</div>

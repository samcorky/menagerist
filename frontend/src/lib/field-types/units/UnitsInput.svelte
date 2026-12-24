<script lang="ts">
	import { Input } from '$lib/components/ui/input/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import type { JsonSchemaProperty } from '$lib/json-schema';
	import { readPropMeta } from '$lib/prop-meta';
	import { parseQuantity, unitList } from './units';

	let {
		value,
		onChange,
		ariaLabel,
		prop
	}: {
		value: unknown;
		onChange: (v: unknown) => void;
		ariaLabel: string;
		prop: JsonSchemaProperty;
	} = $props();

	const units = $derived(unitList(readPropMeta(prop).units) ?? []);
	// A number box and a unit list, joined into the one text the setting holds.
	const parsed = $derived(typeof value === 'string' ? parseQuantity(value, units) : null);
	let number = $derived(parsed?.number ?? '');
	let unit = $derived(parsed?.unit.key ?? units[units.length - 2]?.key ?? units[0]?.key ?? '');

	function emit(nextNumber: string, nextUnit: string) {
		onChange(nextNumber.trim() === '' ? '' : `${nextNumber.trim()} ${nextUnit}`);
	}
</script>

<div class="flex flex-1 gap-2">
	<Input
		type="number"
		min="0"
		step="any"
		value={number}
		oninput={(e) => emit((e.target as HTMLInputElement).value, unit)}
		class="flex-1"
		aria-label="{ariaLabel} amount"
	/>
	<NativeSelect.Root
		value={unit}
		onchange={(e) => emit(number, (e.target as HTMLSelectElement).value)}
		class="w-24"
		aria-label="{ariaLabel} unit"
	>
		{#each units as option (option.key)}
			<NativeSelect.Option value={option.key}>{option.label}</NativeSelect.Option>
		{/each}
	</NativeSelect.Root>
</div>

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
	const fallbackUnit = $derived(units[units.length - 2]?.key ?? units[0]?.key ?? '');
	const parsed = $derived(typeof value === 'string' ? parseQuantity(value, units) : null);

	// The box and the list are held here, not re-read from the emitted text: an empty amount
	// emits '', which says nothing about the unit that was chosen.
	let number = $state('');
	let unit = $state('');
	let seen: unknown = undefined;

	// Follow a value that changed from outside (the first one, a reset), not our own.
	$effect.pre(() => {
		if (value === seen) return;
		seen = value;
		number = parsed?.number ?? '';
		unit = parsed?.unit.key ?? fallbackUnit;
	});

	function emit() {
		const text = number.trim() === '' ? '' : `${number.trim()} ${unit}`;
		seen = text;
		onChange(text);
	}
</script>

<div class="flex flex-1 gap-2">
	<Input
		type="number"
		min="0"
		step="any"
		value={number}
		oninput={(e) => {
			number = (e.target as HTMLInputElement).value;
			emit();
		}}
		class="flex-1"
		aria-label="{ariaLabel} amount"
	/>
	<NativeSelect.Root
		value={unit}
		onchange={(e) => {
			unit = (e.target as HTMLSelectElement).value;
			emit();
		}}
		class="w-24"
		aria-label="{ariaLabel} unit"
	>
		{#each units as option (option.key)}
			<NativeSelect.Option value={option.key}>{option.label}</NativeSelect.Option>
		{/each}
	</NativeSelect.Root>
</div>

<script lang="ts">
	import { Input } from '$lib/components/ui/input/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { readPropMeta } from '$lib/prop-meta';
	import type { JsonSchemaProperty } from '$lib/schema-types';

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

	// A field with its own units offers them as a list; a stored unit outside the list stays.
	const unitKeys = $derived(readPropMeta(prop).unitList?.map((u) => u.key) ?? []);
	let current = $derived(
		typeof value === 'object' && value !== null && !Array.isArray(value)
			? (value as Record<string, string>)
			: {}
	);
</script>

<div class="flex flex-1 gap-2">
	<Input
		type="number"
		value={current.value ?? ''}
		oninput={(e) => onChange({ ...current, value: (e.target as HTMLInputElement).value })}
		class="flex-1"
		placeholder="180"
		aria-label="{ariaLabel} value"
	/>
	{#if unitKeys.length}
		<NativeSelect.Root
			value={current.unit ?? ''}
			onchange={(e) => onChange({ ...current, unit: (e.target as HTMLSelectElement).value })}
			class="w-28"
			aria-label="{ariaLabel} unit"
		>
			<NativeSelect.Option value="">Unit</NativeSelect.Option>
			{#if current.unit && !unitKeys.includes(current.unit)}
				<NativeSelect.Option value={current.unit}>
					{current.unit} (not in the list)
				</NativeSelect.Option>
			{/if}
			{#each unitKeys as key (key)}
				<NativeSelect.Option value={key}>{key}</NativeSelect.Option>
			{/each}
		</NativeSelect.Root>
	{:else}
		<Input
			type="text"
			value={current.unit ?? ''}
			oninput={(e) => onChange({ ...current, unit: (e.target as HTMLInputElement).value })}
			class="w-24"
			placeholder="unit"
			aria-label="{ariaLabel} unit"
		/>
	{/if}
</div>

<script lang="ts">
	import { getContext } from 'svelte';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';
	import { SCHEMA_TYPE_CONTEXT, type SchemaTypeContext } from '$lib/schema-type-context';
	import type { EditorField } from '$lib/schema-types';

	// The two figures a progress field reads: how far along ("done") and out of how many
	// ("total"). Each is another number the item has, stored or worked out.
	let { field, onChange }: { field: EditorField; onChange: (f: EditorField) => void } = $props();

	const ctx = getContext<SchemaTypeContext | undefined>(SCHEMA_TYPE_CONTEXT);

	let numbers = $derived(
		(ctx?.fields ?? []).filter(
			(f) =>
				f.key !== field.key &&
				(f.kind === 'number' || (f.kind === 'computed' && f.config?.result === 'number'))
		)
	);

	const parts = [
		{ part: 'done', label: 'Done' },
		{ part: 'total', label: 'Out of' }
	] as const;

	const chosen = (part: 'done' | 'total') =>
		typeof field.config?.[part] === 'string' ? (field.config[part] as string) : '';

	function choose(part: 'done' | 'total', key: string) {
		onChange({ ...field, config: { ...field.config, [part]: key === '' ? null : key } });
	}
</script>

<div class="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
	{#each parts as { part, label } (part)}
		{const current = $derived(chosen(part))}
		<label class="flex items-center gap-2 text-sm text-muted-foreground">
			{label}
			<NativeSelect
				value={current}
				onchange={(e) => choose(part, (e.target as HTMLSelectElement).value)}
				aria-label="{field.label || 'Progress'}: {label.toLowerCase()}"
			>
				<NativeSelectOption value="">Choose a number</NativeSelectOption>
				{#each numbers as f (f.key)}
					<NativeSelectOption value={f.key}>{f.label}</NativeSelectOption>
				{/each}
				{#if current && !numbers.some((f) => f.key === current)}
					<NativeSelectOption value={current}>{current} (no longer there)</NativeSelectOption>
				{/if}
			</NativeSelect>
		</label>
	{/each}
</div>

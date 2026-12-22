<script lang="ts">
	import { getContext } from 'svelte';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';
	import { SCHEMA_TYPE_CONTEXT, type SchemaTypeContext } from '$lib/schema-type-context';
	import type { EditorField } from '$lib/schema-types';

	// "Show as progress against": which other number field is the total this one is shown
	// against ("14 of 20"). Offered for a number and for a worked-out number.
	let { field, onChange }: { field: EditorField; onChange: (f: EditorField) => void } = $props();

	const ctx = getContext<SchemaTypeContext | undefined>(SCHEMA_TYPE_CONTEXT);

	// Another number the item has: a stored number, or a worked-out field that gives one.
	let totals = $derived(
		(ctx?.fields ?? []).filter(
			(f) =>
				f.key !== field.key &&
				(f.kind === 'number' || (f.kind === 'computed' && f.config?.result === 'number'))
		)
	);
	let against = $derived(typeof field.meta?.against === 'string' ? field.meta.against : '');

	function choose(key: string) {
		const { against: _gone, ...rest } = field.meta ?? {};
		onChange({ ...field, meta: key ? { ...rest, against: key } : rest });
	}
</script>

{#if totals.length > 0 || against}
	<div class="mt-2 flex flex-wrap items-center gap-2">
		<span class="text-sm text-muted-foreground">Show as progress against</span>
		<NativeSelect
			value={against}
			onchange={(e) => choose((e.target as HTMLSelectElement).value)}
			aria-label="{field.label || 'Field'}: show as progress against"
		>
			<NativeSelectOption value="">Not shown as progress</NativeSelectOption>
			{#each totals as f (f.key)}
				<NativeSelectOption value={f.key}>{f.label}</NativeSelectOption>
			{/each}
			{#if against && !totals.some((f) => f.key === against)}
				<NativeSelectOption value={against}>{against} (no longer there)</NativeSelectOption>
			{/if}
		</NativeSelect>
	</div>
{/if}

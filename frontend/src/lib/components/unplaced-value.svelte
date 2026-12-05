<script lang="ts">
	import type { UnmappedFieldResponse } from '$lib/api/client';
	import FieldTargetSelect from '$lib/components/field-target-select.svelte';
	import NewFieldForm from '$lib/components/new-field-form.svelte';
	import type { NewFieldKind } from '$lib/new-field';
	import { sourceFieldName, valueText } from '$lib/review';

	// A source's value that goes nowhere yet, with the places it could go.
	let {
		found,
		source,
		fields,
		own,
		ontarget,
		onadd
	}: {
		found: UnmappedFieldResponse;
		/** The source's name. */
		source: string;
		/** The name of each item field, by key. */
		fields: Record<string, string>;
		/** The keys of the fields only this item has. */
		own: string[];
		ontarget: (target: string) => void;
		/** Add a field for the value; resolves to why it could not be, or null. */
		onadd: (label: string, kind: NewFieldKind) => Promise<string | null>;
	} = $props();

	let adding = $state(false);
	const name = $derived(sourceFieldName(found.source_field));
</script>

<li class="flex flex-wrap items-center justify-between gap-2 py-2">
	<div class="min-w-0 flex-1 basis-40 text-sm">
		<p class="break-words">{name}: {valueText(found.value)}</p>
		<p class="text-xs text-muted-foreground">{source}</p>
	</div>
	{#if found.options.length > 0 || found.new_kinds.length > 0}
		<div class="w-full sm:w-56">
			<FieldTargetSelect
				label="Where {name} from {source} goes"
				options={found.options}
				{fields}
				{own}
				{adding}
				canAdd={found.new_kinds.length > 0}
				{ontarget}
				onadd={() => (adding = true)}
			/>
		</div>
	{:else}
		<p class="text-sm text-muted-foreground">No field fits</p>
	{/if}
	{#if adding}
		<NewFieldForm {name} kinds={found.new_kinds} {onadd} oncancel={() => (adding = false)} />
	{/if}
</li>

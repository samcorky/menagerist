<script lang="ts">
	import type { PlaceResponse, SourceFieldResponse } from '$lib/api/client';
	import FieldTargetSelect from '$lib/components/field-target-select.svelte';
	import NewFieldForm from '$lib/components/new-field-form.svelte';
	import PlaceLookup from '$lib/components/place-lookup.svelte';
	import type { NewFieldKind } from '$lib/new-field';
	import { basisWords, sourceFieldName, valueText } from '$lib/review';

	// A source's value, where it goes if anywhere, and the other places it could go.
	let {
		found,
		source,
		fields,
		own,
		ontarget,
		onadd,
		lookedUp = null,
		onplace,
		onunplace
	}: {
		found: SourceFieldResponse;
		/** The source's name. */
		source: string;
		/** The name of each item field, by key. */
		fields: Record<string, string>;
		/** The keys of the fields only this item has. */
		own: string[];
		ontarget: (target: string) => void;
		/** Add a field for the value; resolves to why it could not be, or null. */
		onadd: (label: string, kind: NewFieldKind) => Promise<string | null>;
		/** The name a chosen place was looked up from. */
		lookedUp?: string | null;
		onplace: (from: string, place: PlaceResponse) => void;
		onunplace: () => void;
	} = $props();

	let adding = $state(false);
	const name = $derived(sourceFieldName(found.source_field));
	const why = $derived(basisWords(found.target ?? null, found.basis, fields));
</script>

<li class="flex flex-wrap items-center justify-between gap-2 py-2">
	<div class="min-w-0 flex-1 basis-40 text-sm">
		<p class="max-h-40 overflow-y-auto break-words whitespace-pre-line">
			{name}: {valueText(found.value)}
		</p>
		<p class="text-xs text-muted-foreground">
			{source}{#if why}&nbsp;·
				<span data-testid="source-field-why">{why}</span>{/if}
		</p>
		{#if found.needs_lookup || lookedUp !== null}
			<PlaceLookup
				name={valueText(found.value)}
				from={lookedUp}
				onchoose={(place) => onplace(valueText(found.value), place)}
				onclear={onunplace}
			/>
		{/if}
	</div>
	{#if found.options.length > 0 || found.new_kinds.length > 0}
		<div class="w-full sm:w-56">
			<FieldTargetSelect
				label="Where {name} from {source} goes"
				value={found.target ?? ''}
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

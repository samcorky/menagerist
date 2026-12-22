<script lang="ts">
	import FormulaSlot from './formula-slot.svelte';
	import type { Catalogue } from '$lib/query/fields';
	import {
		TYPE_WORDS,
		describe,
		isComplete,
		typeOf,
		type Draft,
		type FieldOption,
		type ReadableField,
		type RelationshipOption
	} from '$lib/expression';

	// The formula of a computed field, built by choosing: a calculation, then what goes into each
	// of its places. It edits the tree directly, so there is no text to get wrong.
	let {
		draft,
		fields,
		relationships = [],
		readable = [],
		catalogue = null,
		onChange
	}: {
		draft: Draft;
		fields: FieldOption[];
		relationships?: RelationshipOption[];
		readable?: ReadableField[];
		catalogue?: Catalogue | null;
		onChange: (draft: Draft) => void;
	} = $props();

	let complete = $derived(isComplete(draft, fields));
	let result = $derived(typeOf(draft, fields));
</script>

<div class="space-y-3 rounded-md border border-input/60 bg-muted/20 p-3">
	<FormulaSlot
		{draft}
		expected={null}
		{fields}
		{relationships}
		{readable}
		{catalogue}
		label="Work out"
		{onChange}
	/>
	{#if complete && result}
		<p class="text-sm" aria-live="polite">
			Works out <span class="font-medium">{describe(draft, fields, relationships, readable)}</span>,
			which is
			{TYPE_WORDS[result]}.
		</p>
	{:else}
		<p class="text-sm text-muted-foreground" aria-live="polite">
			Fill in every place to finish the formula.
		</p>
	{/if}
	{#if fields.length === 0 && relationships.length === 0}
		<p class="text-xs text-muted-foreground">
			This type has no fields a formula can use yet. Add a date, number or text field first.
		</p>
	{/if}
</div>

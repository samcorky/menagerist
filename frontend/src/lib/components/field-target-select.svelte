<script lang="ts">
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { ADD_FIELD, fieldName } from '$lib/new-field';

	// Where a source's value goes: one of the item's fields that could take it, or a new one.
	let {
		label,
		value = '',
		options,
		fields,
		own,
		canAdd,
		adding,
		disabled = false,
		ontarget,
		onadd
	}: {
		/** What the list chooses, for its accessible name. */
		label: string;
		value?: string;
		options: string[];
		/** The name of each item field, by key. */
		fields: Record<string, string>;
		/** The keys of the fields only this item has. */
		own: string[];
		canAdd: boolean;
		/** A new field is being filled in, so the list shows that was asked for. */
		adding: boolean;
		disabled?: boolean;
		ontarget: (target: string) => void;
		/** The person asked for a new field. */
		onadd: () => void;
	} = $props();

	function choose(chosen: string) {
		if (chosen === ADD_FIELD) onadd();
		else if (chosen) ontarget(chosen);
	}
</script>

<NativeSelect.Root
	aria-label={label}
	class="w-full"
	{disabled}
	value={adding ? ADD_FIELD : value}
	onchange={(e) => choose(e.currentTarget.value)}
>
	{#if !value}
		<NativeSelect.Option value="">Choose a field…</NativeSelect.Option>
	{/if}
	{#each options as option (option)}
		<NativeSelect.Option value={option}>{fieldName(option, fields, own)}</NativeSelect.Option>
	{/each}
	{#if canAdd}
		<NativeSelect.Option value={ADD_FIELD}>Add to this item…</NativeSelect.Option>
	{/if}
</NativeSelect.Root>

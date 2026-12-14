<script lang="ts">
	import type { PlaceResponse, ReviewRowResponse } from '$lib/api/client';
	import FieldTargetSelect from '$lib/components/field-target-select.svelte';
	import NewFieldForm from '$lib/components/new-field-form.svelte';
	import PlaceLookup from '$lib/components/place-lookup.svelte';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import type { NewFieldKind } from '$lib/new-field';
	import { basisWords, rowStatusWords, sourceFieldName, valueText } from '$lib/review';

	// One field of the record: whether to use it, what the item holds, what would be written and
	// where it goes. Wide screens lay it out as a row of a table, narrow ones as a card.
	let {
		row,
		fields,
		ticked,
		readonly = false,
		own,
		ontick,
		ontarget,
		onadd,
		lookedUp = null,
		onplace,
		onunplace
	}: {
		row: ReviewRowResponse;
		/** The name of each item field a value can go to, by key. */
		fields: Record<string, string>;
		/** The keys of the fields only this item has. */
		own: string[];
		ticked: boolean;
		/** Nothing can be changed: the source's terms allow no apply. */
		readonly?: boolean;
		ontick: (on: boolean) => void;
		ontarget: (target: string) => void;
		/** Add a field for the value; resolves to why it could not be, or null. */
		onadd: (label: string, kind: NewFieldKind) => Promise<string | null>;
		/** The name a chosen place was looked up from. */
		lookedUp?: string | null;
		onplace: (from: string, place: PlaceResponse) => void;
		onunplace: () => void;
	} = $props();

	let adding = $state(false);

	const id = $props.id();
	const name = $derived(sourceFieldName(row.source_field));
	const placed = $derived(row.target !== null);
	const why = $derived(basisWords(row, fields));
	const now = $derived(valueText(row.current));
	// With nowhere to go the source's own value is shown, so the person can see what is left out.
	const incoming = $derived(placed ? valueText(row.converted) : valueText(row.value));
</script>

<li
	class="grid gap-x-3 gap-y-2 px-3 py-3 md:grid-cols-[1.5rem_8rem_1fr_1fr_12rem] md:items-start"
	data-testid="review-row"
>
	<div class="flex items-center gap-2 md:contents">
		<Checkbox
			id="{id}-use"
			checked={ticked}
			disabled={!placed || readonly}
			aria-label="Use {name}"
			onCheckedChange={(on) => ontick(on === true)}
			class="md:mt-0.5"
		/>
		<div class="min-w-0">
			<p class="truncate text-sm font-medium">{name}</p>
			<p class="text-xs text-muted-foreground">{rowStatusWords(row)}</p>
			{#if why}
				<p class="text-xs text-muted-foreground" data-testid="review-row-why">{why}</p>
			{/if}
		</div>
	</div>
	<div class="min-w-0 text-sm">
		<p class="text-xs text-muted-foreground md:hidden">Now</p>
		{#if now}
			<p class="max-h-40 overflow-y-auto break-words whitespace-pre-line">{now}</p>
		{:else}
			<p class="text-muted-foreground">Empty</p>
		{/if}
	</div>
	<div class="min-w-0 text-sm">
		<p class="text-xs text-muted-foreground md:hidden">From the source</p>
		<p
			class="max-h-40 overflow-y-auto break-words whitespace-pre-line {placed
				? ''
				: 'text-muted-foreground'}"
		>
			{incoming}
		</p>
		{#if row.needs_lookup || lookedUp !== null}
			<PlaceLookup
				name={valueText(row.value)}
				from={lookedUp}
				onchoose={(place) => onplace(valueText(row.value), place)}
				onclear={onunplace}
			/>
		{/if}
	</div>
	<div class="min-w-0">
		{#if row.options.length > 0 || row.new_kinds.length > 0}
			<FieldTargetSelect
				label="Where {name} goes"
				value={row.target ?? ''}
				options={row.options}
				{fields}
				{own}
				{adding}
				canAdd={row.new_kinds.length > 0}
				disabled={readonly}
				{ontarget}
				onadd={() => (adding = true)}
			/>
		{:else}
			<p class="text-sm text-muted-foreground">No field fits</p>
		{/if}
	</div>
	{#if adding}
		<div class="md:col-span-full">
			<NewFieldForm {name} kinds={row.new_kinds} {onadd} oncancel={() => (adding = false)} />
		</div>
	{/if}
</li>

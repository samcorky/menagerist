<script lang="ts">
	import FormulaSlot from './formula-slot.svelte';
	import FormulaFilter from './formula-filter.svelte';
	import type { Catalogue } from '$lib/query/fields';
	import { Input } from '$lib/components/ui/input/index.js';
	import {
		NativeSelect,
		NativeSelectOptGroup,
		NativeSelectOption
	} from '$lib/components/ui/native-select/index.js';
	import {
		CONNECTED,
		DIRECTION_WORDS,
		canTypeValue,
		connectedGiving,
		readableTypes,
		emptyCall,
		emptyLiteral,
		fits,
		functionNamed,
		functionsGiving,
		withFunction,
		type Draft,
		type Direction,
		type RelatedFn,
		type FieldOption,
		type ReadableField,
		type RelationshipOption,
		type ValueType
	} from '$lib/expression';

	// One place in a formula: a field of the item, a value typed in, or a calculation with
	// places of its own. `expected` is the type the place needs; null is the top of the formula,
	// which is always a calculation.
	let {
		draft,
		expected,
		fields,
		relationships = [],
		readable = [],
		catalogue = null,
		label,
		onChange
	}: {
		draft: Draft;
		expected: ValueType | null;
		fields: FieldOption[];
		relationships?: RelationshipOption[];
		readable?: ReadableField[];
		/** What a filter on the connected items can name; without it no filter is offered. */
		catalogue?: Catalogue | null;
		label: string;
		onChange: (draft: Draft) => void;
	} = $props();

	let fieldChoices = $derived(
		expected === null ? [] : fields.filter((f) => fits(expected, f.type))
	);
	// Reading connected items is offered among the calculations wherever a number fits.
	let calculations = $derived([
		...functionsGiving(expected),
		...(relationships.length > 0 ? connectedGiving(expected) : [])
	]);
	let groups = $derived([...new Set(calculations.map((f) => f.group))]);
	let modes = $derived(
		[
			fieldChoices.length > 0 ? { value: 'field', label: 'A field of this item' } : null,
			expected !== null && canTypeValue(expected) ? { value: 'literal', label: 'A value' } : null,
			calculations.length > 0 ? { value: 'call', label: 'A calculation' } : null
		].filter((m) => m !== null)
	);
	let mode = $derived(draft === null ? '' : draft.op === 'related' ? 'call' : draft.op);
	let fn = $derived(
		draft?.op === 'call'
			? functionNamed(draft.fn)
			: draft?.op === 'related'
				? CONNECTED.find((c) => c.related === draft.fn)
				: undefined
	);
	let relationship = $derived(
		draft?.op === 'related' ? relationships.find((r) => r.slug === draft.relationship) : undefined
	);

	function chooseMode(next: string) {
		if (next === 'field') onChange({ op: 'field', key: '' });
		else if (next === 'literal' && expected !== null) onChange(emptyLiteral(expected));
		else if (next === 'call') onChange({ op: 'call', fn: '', args: [] });
		else onChange(null);
	}

	function chooseFunction(name: string) {
		const connected = CONNECTED.find((c) => c.name === name);
		if (connected) {
			const kept = draft?.op === 'related' ? draft : null;
			return onChange({
				op: 'related',
				fn: connected.related,
				relationship: kept?.relationship ?? '',
				direction: kept?.direction ?? 'any',
				// Only what the new function can still read is kept.
				...(connected.related === 'count' ? {} : readingOf(kept, connected.related))
			});
		}
		const next = functionNamed(name);
		if (!next) return onChange(null);
		onChange(draft?.op === 'call' ? withFunction(draft, next, fields) : emptyCall(next));
	}

	// The field a connected calculation reads, kept when the new function can still read it.
	function readingOf(kept: Extract<Draft, { op: 'related' }> | null, next: RelatedFn) {
		const on = kept?.on ?? 'item';
		const fits = kept?.result && readableTypes(next).includes(kept.result);
		return fits ? { on, key: kept?.key, result: kept?.result } : { on, key: '', result: undefined };
	}

	let readableHere = $derived(
		draft?.op === 'related' && draft.fn !== 'count'
			? readable.filter(
					(f) => f.on === (draft.on ?? 'item') && readableTypes(draft.fn).includes(f.type)
				)
			: []
	);

	function setArg(index: number, arg: Draft) {
		if (draft?.op !== 'call') return;
		onChange({ ...draft, args: draft.args.map((old, i) => (i === index ? arg : old)) });
	}
</script>

<div class="space-y-2">
	<div class="flex flex-wrap items-center gap-2">
		<span class="w-28 shrink-0 text-sm text-muted-foreground">{label}</span>
		{#if expected !== null}
			<NativeSelect
				value={mode}
				onchange={(e) => chooseMode((e.target as HTMLSelectElement).value)}
				aria-label="{label}: what to use"
			>
				<NativeSelectOption value="">Choose…</NativeSelectOption>
				{#each modes as m (m.value)}
					<NativeSelectOption value={m.value}>{m.label}</NativeSelectOption>
				{/each}
			</NativeSelect>
		{/if}

		{#if draft?.op === 'field'}
			<NativeSelect
				value={draft.key}
				onchange={(e) => onChange({ op: 'field', key: (e.target as HTMLSelectElement).value })}
				aria-label="{label}: field"
			>
				<NativeSelectOption value="">Choose a field…</NativeSelectOption>
				{#each fieldChoices as f (f.key)}
					<NativeSelectOption value={f.key}>{f.label}</NativeSelectOption>
				{/each}
			</NativeSelect>
		{:else if draft?.op === 'literal'}
			{#if draft.type === 'number'}
				<Input
					type="number"
					class="w-32"
					value={String(draft.value)}
					aria-label="{label}: number"
					oninput={(e) =>
						onChange({ ...draft, value: (e.target as HTMLInputElement).valueAsNumber })}
				/>
			{:else if draft.type === 'boolean'}
				<NativeSelect
					value={draft.value ? 'yes' : 'no'}
					onchange={(e) =>
						onChange({ ...draft, value: (e.target as HTMLSelectElement).value === 'yes' })}
					aria-label="{label}: yes or no"
				>
					<NativeSelectOption value="yes">Yes</NativeSelectOption>
					<NativeSelectOption value="no">No</NativeSelectOption>
				</NativeSelect>
			{:else if draft.type === 'date'}
				<Input
					type="date"
					class="w-44"
					value={String(draft.value)}
					aria-label="{label}: date"
					oninput={(e) => onChange({ ...draft, value: (e.target as HTMLInputElement).value })}
				/>
			{:else}
				<Input
					class="w-44"
					value={String(draft.value)}
					placeholder={draft.type === 'partialdate' ? 'Year, or 2026-03-14' : 'Text'}
					aria-label="{label}: {draft.type === 'partialdate' ? 'date' : 'text'}"
					oninput={(e) => onChange({ ...draft, value: (e.target as HTMLInputElement).value })}
				/>
			{/if}
		{:else if draft?.op === 'call' || draft?.op === 'related' || (expected === null && draft === null)}
			<NativeSelect
				value={fn?.name ?? ''}
				onchange={(e) => chooseFunction((e.target as HTMLSelectElement).value)}
				aria-label="{label}: calculation"
			>
				<NativeSelectOption value="">Choose a calculation…</NativeSelectOption>
				{#each groups as group (group)}
					<NativeSelectOptGroup label={group}>
						{#each calculations.filter((f) => f.group === group) as f (f.name)}
							<NativeSelectOption value={f.name}>{f.label}</NativeSelectOption>
						{/each}
					</NativeSelectOptGroup>
				{/each}
			</NativeSelect>
		{/if}
	</div>

	{#if draft?.op === 'related'}
		<div class="ml-3 flex flex-wrap items-center gap-2 border-l border-input pl-3">
			<span class="w-28 shrink-0 text-sm text-muted-foreground">Connection</span>
			<NativeSelect
				value={draft.relationship}
				onchange={(e) => {
					const slug = (e.target as HTMLSelectElement).value;
					const chosen = relationships.find((r) => r.slug === slug);
					onChange({
						...draft,
						relationship: slug,
						direction: chosen?.directional ? draft.direction : 'any'
					});
				}}
				aria-label="{label}: connection type"
			>
				<NativeSelectOption value="">Choose a connection type…</NativeSelectOption>
				{#each relationships as r (r.slug)}
					<NativeSelectOption value={r.slug}>{r.label}</NativeSelectOption>
				{/each}
			</NativeSelect>
			{#if relationship?.directional}
				<NativeSelect
					value={draft.direction}
					onchange={(e) =>
						onChange({ ...draft, direction: (e.target as HTMLSelectElement).value as Direction })}
					aria-label="{label}: direction"
				>
					{#each Object.entries(DIRECTION_WORDS) as [value, words] (value)}
						<NativeSelectOption {value}>{words}</NativeSelectOption>
					{/each}
				</NativeSelect>
			{/if}
			{#if draft.fn !== 'count'}
				<NativeSelect
					value={draft.on ?? 'item'}
					onchange={(e) =>
						onChange({
							...draft,
							on: (e.target as HTMLSelectElement).value === 'connection' ? 'connection' : 'item',
							key: '',
							result: undefined
						})}
					aria-label="{label}: read from"
				>
					<NativeSelectOption value="item">The connected items</NativeSelectOption>
					<NativeSelectOption value="connection">The connections themselves</NativeSelectOption>
				</NativeSelect>
				<NativeSelect
					value={draft.key ?? ''}
					onchange={(e) => {
						const chosen = readableHere.find(
							(f) => f.key === (e.target as HTMLSelectElement).value
						);
						onChange({ ...draft, key: chosen?.key ?? '', result: chosen?.type });
					}}
					aria-label="{label}: field to read"
				>
					<NativeSelectOption value="">Choose a field…</NativeSelectOption>
					{#each readableHere as f (f.key + f.type)}
						<NativeSelectOption value={f.key}>{f.label}</NativeSelectOption>
					{/each}
				</NativeSelect>
			{/if}
			{#if catalogue && (draft.on ?? 'item') === 'item'}
				<div class="basis-full">
					<FormulaFilter
						where={draft.where}
						{catalogue}
						label="Which items"
						onChange={(where) => {
							const { where: _dropped, ...rest } = draft;
							onChange(where ? { ...rest, where } : rest);
						}}
					/>
				</div>
			{/if}
		</div>
	{:else if draft?.op === 'call' && fn}
		<div class="ml-3 space-y-2 border-l border-input pl-3">
			{#each fn.params as param, i (i)}
				<FormulaSlot
					draft={draft.args[i] ?? null}
					expected={param.type}
					{fields}
					{relationships}
					{readable}
					{catalogue}
					label={param.label}
					onChange={(arg) => setArg(i, arg)}
				/>
			{/each}
		</div>
	{/if}
</div>

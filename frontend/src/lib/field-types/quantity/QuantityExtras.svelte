<script lang="ts">
	import { BookmarkPlus, Plus, X } from '@lucide/svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import PresetPickerDialog from '$lib/components/preset-picker-dialog.svelte';
	import SavePresetDialog from '$lib/components/save-preset-dialog.svelte';
	import { listUnits, unitsToDefinition, type Preset } from '$lib/presets';
	import type { EditorField } from '$lib/schema-types';
	import { allUnitLists } from '../units/units';
	import { MAX_UNITS, rebased, withUnitsFrom, type UnitEntry } from './unit-list';

	let {
		field,
		onChange
	}: {
		field: EditorField;
		onChange: (f: EditorField) => void;
	} = $props();

	const lists = allUnitLists();
	const units = $derived(field.meta?.unitList ?? []);
	let draft = $state('');
	let savePresetOpen = $state(false);
	let pickerOpen = $state(false);

	function setUnits(next: UnitEntry[] | undefined) {
		const { unitList: _dropped, ...meta } = field.meta ?? {};
		const list = next?.length ? rebased(next) : [];
		onChange({ ...field, meta: list.length ? { ...meta, unitList: list } : meta });
	}

	/** Add a shipped list's units to the field's own. */
	function startFrom(name: string) {
		const list = lists.find((l) => l.name === name);
		if (!list) return;
		const shipped = list.units.map((u) => ({
			key: u.key,
			...(u.factor ? { factor: u.factor } : {})
		}));
		setUnits(withUnitsFrom(units, shipped));
	}

	/** Add a saved list's units to the field's own, as a shipped list's are. */
	function useSavedList(preset: Preset) {
		setUnits(withUnitsFrom(units, listUnits(preset)));
	}

	function add() {
		const key = draft.trim();
		draft = '';
		if (
			key &&
			units.length < MAX_UNITS &&
			!units.some((u) => u.key.toLowerCase() === key.toLowerCase())
		) {
			setUnits([...units, { key }]);
		}
	}

	function setFactor(index: number, text: string) {
		const factor = Number(text);
		setUnits(
			units.map((u, i) => {
				if (i !== index) return u;
				return text.trim() !== '' && factor > 0 ? { key: u.key, factor } : { key: u.key };
			})
		);
	}
</script>

<div class="space-y-2">
	<Label for="quantity-units-{field.key}">Units</Label>
	<NativeSelect.Root
		id="quantity-units-{field.key}"
		value=""
		onchange={(e) => {
			startFrom((e.target as HTMLSelectElement).value);
			(e.target as HTMLSelectElement).value = '';
		}}
	>
		<NativeSelect.Option value="">
			{units.length ? 'Add units from…' : 'Any text, or start from…'}
		</NativeSelect.Option>
		{#each lists as list (list.name)}
			<NativeSelect.Option value={list.name}>{list.label}</NativeSelect.Option>
		{/each}
	</NativeSelect.Root>

	{#if units.length}
		<ul class="space-y-1.5">
			{#each units as unit, index (unit.key)}
				<li class="flex items-center gap-2">
					<span class="w-20 truncate text-sm">{unit.key}</span>
					<Input
						type="number"
						min="0"
						step="any"
						value={unit.factor ?? ''}
						onchange={(e) => setFactor(index, (e.target as HTMLInputElement).value)}
						placeholder="Worth, in {units[0].key}"
						aria-label="{unit.key} is worth, in {units[0].key}"
						class="flex-1"
						disabled={index === 0}
					/>
					<Button
						type="button"
						variant="ghost"
						size="icon"
						aria-label="Remove {unit.key}"
						onclick={() => setUnits(units.filter((_, i) => i !== index))}
					>
						<X class="size-4" />
					</Button>
				</li>
			{/each}
		</ul>
		<div class="flex gap-2">
			<Input
				bind:value={draft}
				placeholder="Add a unit"
				aria-label="Add a unit"
				onkeydown={(e) => {
					if (e.key === 'Enter') {
						e.preventDefault();
						add();
					}
				}}
			/>
			<Button type="button" variant="outline" size="icon" aria-label="Add unit" onclick={add}>
				<Plus class="size-4" />
			</Button>
		</div>
		<div class="flex flex-wrap items-center gap-2">
			<Button
				type="button"
				variant="ghost"
				size="sm"
				class="h-7 text-xs"
				onclick={() => (savePresetOpen = true)}
			>
				<BookmarkPlus class="size-3" />
				Save these units as a list
			</Button>
		</div>
		<p class="text-xs text-muted-foreground">
			Items pick one of these. The first is the base; give the others their worth in it so values
			can be compared later.
		</p>
	{:else}
		<p class="text-xs text-muted-foreground">
			Units are typed as text. Start from a list to pick them instead.
		</p>
	{/if}
	<Button
		type="button"
		variant="ghost"
		size="sm"
		class="h-7 text-xs"
		onclick={() => (pickerOpen = true)}
	>
		Use a saved list
	</Button>
</div>

<SavePresetDialog
	open={savePresetOpen}
	kind="unit_list"
	definition={unitsToDefinition(units)}
	onOpenChange={(v) => (savePresetOpen = v)}
	onSaved={() => {}}
/>

<PresetPickerDialog
	open={pickerOpen}
	kind="unit_list"
	title="Use a saved unit list"
	onOpenChange={(v) => (pickerOpen = v)}
	onPick={useSavedList}
/>

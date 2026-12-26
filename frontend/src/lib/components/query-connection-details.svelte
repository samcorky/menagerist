<script lang="ts">
	import { Plus, X } from '@lucide/svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import QueryValueInput from '$lib/components/query-value-input.svelte';
	import {
		conditionFor,
		fieldOf,
		fieldSubject,
		operatorLabel,
		withDetails,
		withOperator,
		type BuilderView,
		type RelationshipChoice
	} from '$lib/query/builder';
	import { detailCatalogue, filterableFields } from '$lib/query/fields';
	import { operatorsForKind, operatorTakesValue } from '$lib/query/operators';
	import { isGroup, type Condition } from '$lib/query/types';

	type ConnectionRow = Extract<Condition, { kind: 'connection' }>;

	let {
		condition,
		name,
		type,
		view,
		onchange
	}: {
		condition: ConnectionRow;
		/** The connection row's accessible name, e.g. "Condition 2". */
		name: string;
		type: RelationshipChoice;
		view: BuilderView;
		onchange: (condition: Condition) => void;
	} = $props();

	const catalogue = $derived(detailCatalogue(type));
	const fields = $derived(filterableFields(catalogue));
	const rows = $derived(condition.details?.children ?? []);
	// The value inputs read their field from this connection type, not from the item types.
	const inner = $derived<BuilderView>({ ...view, catalogue });

	const subjectOfField = (field: (typeof fields)[number]) =>
		fieldSubject(field.type, field.key, field.subKey);

	function fresh(subject: string): Condition {
		return conditionFor(subject, catalogue);
	}

	function change(index: number, next: Condition) {
		onchange(
			withDetails(
				condition,
				rows.map((row, i) => (i === index ? next : row))
			)
		);
	}
</script>

{#if rows.length > 0}
	<div class="flex flex-col gap-2">
		<p class="text-sm font-medium">Where the connection…</p>
		<ul class="flex flex-col gap-2">
			{#each rows as row, index (index)}
				{const label = $derived(`${name}, connection detail ${index + 1}`)}
				<li class="flex flex-wrap items-start gap-2">
					{#if isGroup(row) || row.kind !== 'field'}
						<p class="flex-1 text-sm text-muted-foreground">A combined rule, kept as saved.</p>
					{:else}
						{const field = $derived(fieldOf(row, catalogue))}
						<NativeSelect.Root
							class="min-w-0 flex-1 basis-36 sm:max-w-48 [&_select]:h-9"
							aria-label="{label}, field"
							value={fieldSubject(row.type ?? '', row.key ?? '', row.sub_key)}
							onchange={(e) => change(index, fresh(e.currentTarget.value))}
						>
							{#if !field}
								<NativeSelect.Option
									value={fieldSubject(row.type ?? '', row.key ?? '', row.sub_key)}
								>
									{row.key} (no longer exists)
								</NativeSelect.Option>
							{/if}
							{#each fields as f (subjectOfField(f))}
								<NativeSelect.Option value={subjectOfField(f)}>{f.label}</NativeSelect.Option>
							{/each}
						</NativeSelect.Root>
						{#if field}
							<NativeSelect.Root
								class="min-w-0 flex-1 basis-28 sm:max-w-40 [&_select]:h-9"
								aria-label="{label}, how to compare"
								value={row.op}
								onchange={(e) => change(index, withOperator(row, e.currentTarget.value, catalogue))}
							>
								{#each operatorsForKind(field.kind) as op (op)}
									<NativeSelect.Option value={op}>
										{operatorLabel(field.kind, op)}
									</NativeSelect.Option>
								{/each}
							</NativeSelect.Root>
							{#if operatorTakesValue(row.op)}
								<div class="min-w-0 flex-1 basis-48">
									<QueryValueInput
										condition={row}
										name={label}
										view={inner}
										onchange={(next) => change(index, next)}
									/>
								</div>
							{/if}
						{/if}
					{/if}
					<Button
						variant="ghost"
						size="icon"
						class="ml-auto"
						aria-label="Remove {label}"
						onclick={() =>
							onchange(
								withDetails(
									condition,
									rows.filter((_, i) => i !== index)
								)
							)}
					>
						<X />
					</Button>
				</li>
			{/each}
		</ul>
	</div>
{/if}

{#if fields.length > 0}
	<Button
		variant="outline"
		size="sm"
		class="min-h-9 w-fit"
		disabled={!view.canAddCondition}
		aria-label="{name}, filter the connection's details"
		onclick={() => onchange(withDetails(condition, [...rows, fresh(subjectOfField(fields[0]))]))}
	>
		<Plus />
		{rows.length > 0 ? 'Add a detail' : 'Where the connection…'}
	</Button>
{/if}

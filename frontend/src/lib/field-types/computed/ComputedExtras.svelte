<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import { fetchAllEdgeTypes } from '$lib/edge-types';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { fetchItemFields, fetchSavedFields, type ItemField } from '$lib/item-fields';
	import { buildCatalogue, type SavedField } from '$lib/query/fields';
	import type { NodeTypeResponse } from '$lib/api/client';
	import { connectionFields, itemFields } from '$lib/related-fields';
	import FormulaBuilder from '$lib/components/formula-builder.svelte';
	import ProgressAgainstField from '$lib/components/progress-against-field.svelte';
	import { SCHEMA_TYPE_CONTEXT, type SchemaTypeContext } from '$lib/schema-type-context';
	import type { EditorField } from '$lib/schema-types';
	import {
		fieldOptions,
		toExpression,
		typeOf,
		type Draft,
		type ReadableField,
		type RelationshipOption
	} from '$lib/expression';

	let { field, onChange }: { field: EditorField; onChange: (f: EditorField) => void } = $props();

	const ctx = getContext<SchemaTypeContext | undefined>(SCHEMA_TYPE_CONTEXT);

	let fields = $derived(fieldOptions(ctx?.fields ?? [], field.key));
	// The connection types a formula can count; none until they are read, or if they cannot be.
	let relationships = $state<RelationshipOption[]>([]);
	let readable = $state<ReadableField[]>([]);
	// What a filter on the connected items can name: every item type and field.
	let types = $state<NodeTypeResponse[] | null>(null);
	let itemFieldList = $state<ItemField[] | null>(null);
	let savedFieldList = $state<SavedField[] | null>(null);
	let catalogue = $derived(
		types ? buildCatalogue(types, true, itemFieldList, savedFieldList) : null
	);
	onMount(async () => {
		void fetchItemFields().then((found) => (itemFieldList = found));
		void fetchSavedFields().then((found) => (savedFieldList = found));
		const [edgeTypes, nodeTypes] = await Promise.all([fetchAllEdgeTypes(), fetchAllNodeTypes()]);
		types = nodeTypes;
		relationships = (edgeTypes ?? []).map((t) => ({
			slug: t.slug,
			label: t.label,
			directional: t.directional
		}));
		readable = [...itemFields(nodeTypes ?? []), ...connectionFields(edgeTypes ?? [])];
	});

	let draft = $derived((field.config?.draft ?? null) as Draft);

	// The tree and its type are kept beside the draft, so saving needs nothing else to know them.
	function change(next: Draft) {
		const expression = toExpression(next, fields);
		onChange({
			...field,
			config: {
				...field.config,
				draft: next,
				expression,
				result: expression ? typeOf(next, fields) : null
			}
		});
	}
</script>

<div class="mt-2">
	<FormulaBuilder {draft} {fields} {relationships} {readable} {catalogue} onChange={change} />
	{#if field.config?.result === 'number'}
		<ProgressAgainstField {field} {onChange} />
	{/if}
</div>

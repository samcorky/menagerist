<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import { fetchAllEdgeTypes } from '$lib/edge-types';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { connectionFields, itemFields } from '$lib/related-fields';
	import FormulaBuilder from '$lib/components/formula-builder.svelte';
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
	onMount(async () => {
		const [edgeTypes, nodeTypes] = await Promise.all([fetchAllEdgeTypes(), fetchAllNodeTypes()]);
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
	<FormulaBuilder {draft} {fields} {relationships} {readable} onChange={change} />
</div>

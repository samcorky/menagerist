import { register } from '../registry';
import ScalarInput from '../ScalarInput.svelte';
import { readPropMeta, withPropMeta } from '$lib/prop-meta';
import type { JsonSchemaProperty } from '$lib/schema-types';
import { fromExpression } from '$lib/expression';
import ComputedExtras from './ComputedExtras.svelte';
import ComputedView from './ComputedView.svelte';

// A field worked out from the item's other fields when it is read (#122). It holds no value of
// its own, so the form has no row for it, and the server refuses a stored one; the item page
// shows what the server worked out, and the formula builder (`ComputedExtras`) writes its
// expression. Shape alone cannot tell it from nothing, so it only matches an explicit kind.
register({
	kind: 'computed',
	label: 'Worked out',
	canBeSubField: false,
	valueless: true,
	searchable: false,
	highlightable: true,
	// The tree and its type are set only once the formula is finished; until then the server
	// refuses the field and says why.
	toSchema: (f) =>
		withPropMeta({ title: f.label } as JsonSchemaProperty, {
			kind: 'computed',
			expression: f.config?.expression ?? undefined,
			result: typeof f.config?.result === 'string' ? f.config.result : undefined
		}),
	fromSchema: (key, prop, required) => {
		const meta = readPropMeta(prop);
		return meta.kind === 'computed'
			? {
					key,
					label: prop.title,
					kind: 'computed',
					required,
					options: [],
					subFields: [],
					config: {
						draft: fromExpression(meta.expression),
						expression: meta.expression ?? null,
						result: meta.result ?? null
					}
				}
			: null;
	},
	InputWidget: ScalarInput,
	ViewWidget: ComputedView,
	EditorExtras: ComputedExtras
});

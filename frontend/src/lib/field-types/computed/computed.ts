import { register } from '../registry';
import ScalarInput from '../ScalarInput.svelte';
import { readPropMeta } from '$lib/schema-meta';
import type { JsonSchemaProperty } from '$lib/schema-types';
import ComputedView from './ComputedView.svelte';

// A field worked out from the item's other fields when it is read (#122). It holds no value of
// its own, so the form has no row for it, and the server refuses a stored one; the item page
// shows what the server worked out. Shape alone cannot tell it from nothing, so it only
// matches an explicit kind. It is not offered in the kind dropdowns until the formula builder
// can write one, but the schema editor keeps one it loads exactly as it was.
register({
	kind: 'computed',
	label: 'Computed',
	canBeSubField: false,
	valueless: true,
	selectable: false,
	searchable: false,
	toSchema: (f) => ({ ...f.raw, title: f.label }) as JsonSchemaProperty,
	fromSchema: (key, prop, required) =>
		readPropMeta(prop).kind === 'computed'
			? {
					key,
					label: prop.title,
					kind: 'computed',
					required,
					options: [],
					subFields: [],
					raw: prop as Record<string, unknown>
				}
			: null,
	InputWidget: ScalarInput,
	ViewWidget: ComputedView
});

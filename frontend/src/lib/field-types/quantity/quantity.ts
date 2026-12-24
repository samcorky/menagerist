import { register } from '../registry';
import { readPropMeta } from '$lib/schema-meta';
import { quantityText } from './format';
import QuantityExtras from './QuantityExtras.svelte';
import QuantityInput from './QuantityInput.svelte';
import QuantityView from './QuantityView.svelte';

// Shape alone (an object with `value`/`unit`) is not distinctive enough to infer from -
// a future kind could use the same shape - so this only matches an explicit kind.
register({
	kind: 'quantity',
	label: 'Quantity',
	canBeSubField: true,
	highlightable: true,
	formatText: (value) => {
		const text = quantityText(value);
		return text === '' ? null : text;
	},
	// A field with its own unit list limits `unit` to those keys, so the server refuses any other.
	toSchema: (f) => ({
		title: f.label,
		type: 'object',
		properties: {
			value: { title: 'Value', type: 'number' },
			unit: f.meta?.unitList?.length
				? { title: 'Unit', type: 'string', enum: f.meta.unitList.map((u) => u.key) }
				: { title: 'Unit', type: 'string' }
		}
	}),
	fromSchema: (key, prop, required) =>
		prop.type === 'object' && readPropMeta(prop).kind === 'quantity'
			? { key, label: prop.title, kind: 'quantity', required, options: [], subFields: [] }
			: null,
	EditorExtras: QuantityExtras,
	InputWidget: QuantityInput,
	ViewWidget: QuantityView
});

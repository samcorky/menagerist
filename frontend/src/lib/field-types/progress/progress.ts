import { register } from '../registry';
import { readPropMeta, withPropMeta } from '$lib/prop-meta';
import ScalarInput from '../ScalarInput.svelte';
import ProgressExtras from './ProgressExtras.svelte';

// A figure shown against another, "14 of 20" with a bar (#346). It holds no value: it reads two
// other number fields of the item, stored or worked out, so it takes part in everything fields do
// (order, subtypes, archiving, packs, export) while the figures stay where they are entered.
// Shape alone cannot tell it from nothing, so it only matches an explicit kind.
register({
	kind: 'progress',
	label: 'Progress',
	canBeSubField: false,
	valueless: true,
	searchable: false,
	highlightable: true,
	toSchema: (f) =>
		withPropMeta(
			{ title: f.label, type: 'null' as const },
			{
				kind: 'progress',
				done: typeof f.config?.done === 'string' ? f.config.done : undefined,
				total: typeof f.config?.total === 'string' ? f.config.total : undefined
			}
		),
	fromSchema: (key, prop, required) => {
		const meta = readPropMeta(prop);
		return meta.kind === 'progress'
			? {
					key,
					label: prop.title,
					kind: 'progress',
					required,
					options: [],
					subFields: [],
					config: {
						done: typeof meta.done === 'string' ? meta.done : null,
						total: typeof meta.total === 'string' ? meta.total : null
					}
				}
			: null;
	},
	InputWidget: ScalarInput,
	EditorExtras: ProgressExtras
});

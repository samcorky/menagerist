import { readPropMeta } from '$lib/prop-meta';
import { registerCore } from '../core';
import UnitsInput from './UnitsInput.svelte';
import UnitsView from './UnitsView.svelte';

/**
 * A setting written as a number and a unit from a shipped list, such as `2 GiB`. Chosen only by
 * an explicit `kind` (rank 0) and has no schema-editor half, so item types never offer it; the
 * item `quantity` field is the schema-editor kind that reads the same lists.
 */
registerCore({
	kind: 'units',
	label: 'Size',
	matches: (prop) => prop.type === 'string' && readPropMeta(prop).kind === 'units',
	rank: () => 0,
	InputWidget: UnitsInput,
	ViewWidget: UnitsView
});

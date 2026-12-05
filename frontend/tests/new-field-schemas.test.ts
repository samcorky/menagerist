import { describe, expect, it } from 'vitest';
import '$lib/field-types';
import { propertyFromField } from '$lib/field-types/registry';
import type { EditorField } from '$lib/schema-types';
import contract from '../../shared/contracts/new-field-schemas.json';

describe('a field added outside the editor', () => {
	it.each(contract.fields)('has the shape the editor gives a $kind field', ({ kind, schema }) => {
		const field: EditorField = {
			key: 'label',
			label: 'Label',
			kind: kind as EditorField['kind'],
			required: false,
			options: [],
			subFields: []
		};

		expect(propertyFromField(field)).toEqual(schema);
	});
});

import { describe, it, expect } from 'vitest';
import '../src/lib/field-types';
import {
	fieldFromProperty,
	getDescriptor,
	propertyFromField
} from '../src/lib/field-types/registry';
import { coreForProp } from '../src/lib/field-types/core';
import type { JsonSchemaProperty } from '../src/lib/json-schema';

const age = {
	title: 'Age',
	'x-menagerist': {
		kind: 'computed',
		result: 'number',
		expression: { v: 1, expr: { op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] } }
	}
} as unknown as JsonSchemaProperty;

describe('computed field kind', () => {
	it('is found only by its explicit kind, and holds no value', () => {
		expect(coreForProp(age)?.kind).toBe('computed');
		expect(coreForProp({ type: 'number', title: 'N' } as JsonSchemaProperty)?.kind).toBe('number');
		expect(getDescriptor('computed')?.valueless).toBe(true);
	});

	it('is not offered in the kind dropdowns until the builder can write one', () => {
		expect(getDescriptor('computed')?.selectable).toBe(false);
	});

	it('survives open, edit and save exactly as it was', () => {
		const field = fieldFromProperty('age', age, false);
		expect(field.kind).toBe('computed');
		const saved = propertyFromField({ ...field, label: 'How old' });
		expect(saved).toEqual({ ...age, title: 'How old' });
	});
});

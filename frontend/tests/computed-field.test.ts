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

	it('is offered in the kind dropdowns, with the formula builder beneath', () => {
		expect(getDescriptor('computed')?.selectable).not.toBe(false);
		expect(getDescriptor('computed')?.EditorExtras).toBeDefined();
	});

	it('survives open, edit and save exactly as it was', () => {
		const field = fieldFromProperty('age', age, false);
		expect(field.kind).toBe('computed');
		expect(field.config?.draft).toEqual({
			op: 'call',
			fn: 'age',
			args: [{ op: 'field', key: 'born' }]
		});
		const saved = propertyFromField({ ...field, label: 'How old' });
		expect(saved).toEqual({ ...age, title: 'How old' });
	});

	it('is saved without a formula until one is finished, so the server says what is missing', () => {
		const saved = propertyFromField({
			key: 'age',
			label: 'Age',
			kind: 'computed',
			required: false,
			options: [],
			subFields: [],
			config: { draft: null, expression: null, result: null }
		});
		expect(JSON.parse(JSON.stringify(saved))).toEqual({
			title: 'Age',
			'x-menagerist': { kind: 'computed' }
		});
	});
});

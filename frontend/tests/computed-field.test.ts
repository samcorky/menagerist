import { describe, it, expect } from 'vitest';
import '../src/lib/field-types';
import {
	fieldFromProperty,
	getDescriptor,
	propertyFromField
} from '../src/lib/field-types/registry';
import { coreForProp } from '../src/lib/field-types/core';
import type { JsonSchemaProperty } from '../src/lib/json-schema';
import { buildCatalogue, filterableFields, sortableFields } from '../src/lib/query/fields';
import { automaticTotals } from '../src/lib/totals';
import { operatorsForKind } from '../src/lib/query/operators';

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

describe('a worked-out field in a search', () => {
	const person = {
		slug: 'person',
		label: 'Person',
		attributes_schema: {
			type: 'object',
			properties: {
				born: { title: 'Born', 'x-menagerist': { kind: 'partialdate' }, type: 'string' },
				age: {
					title: 'Age',
					'x-menagerist': { kind: 'computed', result: 'number', expression: { v: 1 } }
				},
				mystery: { title: 'Mystery', 'x-menagerist': { kind: 'computed', result: 'rating' } }
			}
		}
	};
	const catalogue = buildCatalogue([person]);

	it('is filtered and sorted as the kind of value it gives', () => {
		const age = catalogue.fields.find((f) => f.key === 'age');
		expect(age?.kind).toBe('number');
		expect(age?.label).toBe('Age');
		expect(filterableFields(catalogue).map((f) => f.key)).toContain('age');
		expect(sortableFields(catalogue).map((f) => f.key)).toContain('age');
		expect(operatorsForKind(age!.kind)).toContain('>=');
	});

	it('is left out when it gives a kind a search cannot read', () => {
		expect(filterableFields(catalogue).map((f) => f.key)).not.toContain('mystery');
	});

	it('keeps its archived state', () => {
		const archived = buildCatalogue([
			{
				...person,
				attributes_schema: {
					type: 'object',
					properties: {
						age: {
							...person.attributes_schema.properties.age,
							'x-menagerist': {
								kind: 'computed',
								result: 'number',
								archived: true
							}
						}
					}
				}
			}
		]);
		expect(archived.fields[0].archived).toBe(true);
		expect(filterableFields(archived)).toEqual([]);
	});

	it('is offered as a total as the kind it gives', () => {
		const numbers = buildCatalogue([
			{
				...person,
				attributes_schema: {
					type: 'object',
					properties: {
						...person.attributes_schema.properties,
						size: { title: 'Size', type: 'number' }
					}
				}
			}
		]);
		const keys = automaticTotals(numbers, ['person']).map((t) => ('key' in t ? t.key : ''));
		expect(keys).toContain('size');
		expect(keys).toContain('age');
	});
});

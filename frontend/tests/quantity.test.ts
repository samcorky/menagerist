import { describe, it, expect } from 'vitest';
import { quantityText } from '../src/lib/field-types/quantity/format';
import { getDescriptor, fieldFromProperty, propertyFromField } from '../src/lib/field-types';
import type { JsonSchemaProperty } from '../src/lib/schema-types';

describe('quantityText', () => {
	it('joins value and unit with a space', () => {
		expect(quantityText({ value: 180, unit: 'g' })).toBe('180 g');
	});

	it('shows just the value or just the unit when the other is missing', () => {
		expect(quantityText({ value: 180 })).toBe('180');
		expect(quantityText({ unit: 'g' })).toBe('g');
	});

	it('returns an empty string for no value, non-object, or empty unit', () => {
		expect(quantityText({})).toBe('');
		expect(quantityText(undefined)).toBe('');
		expect(quantityText('180 g')).toBe('');
		expect(quantityText({ value: 180, unit: '' })).toBe('180');
	});

	it('accepts a numeric string value, as read-mode rendering passes through attributesToRows', () => {
		expect(quantityText({ value: '180', unit: 'g' })).toBe('180 g');
		expect(quantityText({ value: '180' })).toBe('180');
		expect(quantityText({ value: '', unit: 'g' })).toBe('g');
		expect(quantityText({ value: 'not-a-number', unit: 'g' })).toBe('g');
	});
});

describe('quantity descriptor', () => {
	const quantityProp = {
		title: 'Weight',
		type: 'object',
		properties: {
			value: { title: 'Value', type: 'number' },
			unit: { title: 'Unit', type: 'string' }
		},
		'x-menagerist': { kind: 'quantity' }
	} as JsonSchemaProperty;

	it('is registered and matched only by its explicit kind', () => {
		expect(getDescriptor('quantity')).toBeDefined();
		expect(fieldFromProperty('weight', quantityProp, false).kind).toBe('quantity');

		const plainObject = {
			title: 'Weight',
			type: 'object',
			properties: quantityProp.type === 'object' ? quantityProp.properties : {}
		} as JsonSchemaProperty;
		expect(fieldFromProperty('weight', plainObject, false).kind).toBe('opaque');
	});

	it('round-trips through the editor field', () => {
		expect(propertyFromField(fieldFromProperty('weight', quantityProp, false))).toEqual(
			quantityProp
		);
	});

	it('is offered as a group sub-field', () => {
		expect(getDescriptor('quantity')?.canBeSubField).toBe(true);
	});

	it('formatText renders "{value} {unit}" or null when empty', () => {
		const desc = getDescriptor('quantity')!;
		expect(desc.formatText?.({ value: 180, unit: 'g' }, quantityProp)).toBe('180 g');
		expect(desc.formatText?.({}, quantityProp)).toBeNull();
	});

	it('writes the constrained object shape for a new field', () => {
		const field = {
			key: 'weight',
			label: 'Weight',
			kind: 'quantity',
			required: false,
			options: [],
			subFields: []
		};
		expect(propertyFromField(field)).toEqual(quantityProp);
	});
});

describe('a quantity with its own units', () => {
	const units = [{ key: 'g' }, { key: 'kg', factor: 1000 }];
	const field = {
		key: 'weight',
		label: 'Weight',
		kind: 'quantity',
		required: false,
		options: [],
		subFields: [],
		meta: { kind: 'quantity', unitList: units }
	};

	it('limits the unit to its list, and keeps the list as it loads', () => {
		const prop = propertyFromField(field) as unknown as {
			properties: { unit: { enum?: string[] } };
			'x-menagerist': { unitList: unknown };
		};

		expect(prop.properties.unit.enum).toEqual(['g', 'kg']);
		expect(prop['x-menagerist'].unitList).toEqual(units);
		expect(fieldFromProperty('weight', prop as unknown as JsonSchemaProperty, false)?.meta).toEqual(
			expect.objectContaining({ unitList: units })
		);
	});

	it('leaves the unit as any text without a list', () => {
		const prop = propertyFromField({ ...field, meta: { kind: 'quantity' } }) as unknown as {
			properties: { unit: { enum?: string[] } };
		};

		expect(prop.properties.unit.enum).toBeUndefined();
	});
});

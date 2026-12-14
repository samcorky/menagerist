import { describe, expect, it } from 'vitest';
import '$lib/field-types';
import { propertyFromField, fieldFromProperty } from '$lib/field-types/registry';
import {
	areaOf,
	blurPlace,
	locationSummary,
	locationText,
	precisionOf,
	roundCoordinate
} from '$lib/field-types/location/format';
import { attributesToRows, rowsToAttributes } from '$lib/attribute-rows';
import { createSafeValidator } from '$lib/safe-validator';
import { clientErrorsToFields, serverErrorsToFields } from '$lib/validation-messages';
import type { AttributesSchema, JsonSchemaProperty } from '$lib/schema-types';
import { roundsPlaces, type PresetBundle } from '$lib/preset-packs';
import contract from '../../shared/contracts/location-values.json';

const prop = contract.schema as unknown as JsonSchemaProperty;
const schema: AttributesSchema = {
	$schema: 'https://json-schema.org/draft/2020-12/schema',
	type: 'object',
	properties: { where: prop }
};

/** The first message the item form would show for the field. */
function messageFor(value: unknown): string | undefined {
	const errors = createSafeValidator(schema as object).validate({ where: value });
	return clientErrorsToFields(schema, errors).where;
}

describe('a location field', () => {
	it('is written to a schema as the contract has it, and read back', () => {
		const field = fieldFromProperty('where', prop, false);

		expect(field.kind).toBe('location');
		expect(propertyFromField(field)).toEqual(contract.schema);
	});

	it.each(contract.valid)('accepts %o', (value) => {
		expect(messageFor(value)).toBeUndefined();
	});

	it.each(contract.invalid)('refuses $value with "$message"', ({ value, message }) => {
		expect(messageFor(value)).toBe(message);
	});

	it('words a server error on one part as the field would', () => {
		const errors = serverErrorsToFields(schema, [
			{ path: '/where/lat', keyword: 'maximum', value: 90, message: 'raw' }
		]);

		expect(errors).toEqual({ where: 'Latitude must be between -90 and 90' });
	});

	it.each(contract.formatted)('reads $coordinates', (entry) => {
		expect(locationText(entry.value, 'coordinates')).toBe(entry.coordinates);
		expect(locationText(entry.value, 'both')).toBe(entry.both);
		expect(locationText(entry.value, 'label')).toBe(entry.label);
		expect(locationSummary(entry.value)).toBe(entry.summary);
	});

	it('reads parts held as text, and nothing as nothing', () => {
		expect(locationText({ lat: '51.5', lon: '-0.1' })).toBe('51.5, -0.1');
		expect(locationText({ lat: '', lon: '' })).toBe('');
		expect(locationText(undefined)).toBe('');
		expect(roundCoordinate(1.23456789)).toBe(1.234568);
	});

	it('is saved as numbers, and left out when nothing was typed', () => {
		const filled = { lat: '51.5', lon: '-0.1', label: 'Here' };

		expect(rowsToAttributes([{ key: 'where', value: filled }], schema)).toEqual({
			where: { lat: 51.5, lon: -0.1, label: 'Here' }
		});
		expect(rowsToAttributes([{ key: 'where', value: {} }], schema)).toEqual({});
	});

	describe('precision', () => {
		const home = { lat: 51.507351, lon: -0.127758, label: '10 Downing Street' };

		it('rounds when shown and drops the name of a reduced place', () => {
			expect(blurPlace(home, 'exact')).toBe(home);
			expect(blurPlace(home, '100m')).toEqual({ lat: 51.507, lon: -0.128 });
			expect(blurPlace(home, '1km')).toEqual({ lat: 51.51, lon: -0.13 });
			expect(blurPlace(home, '10km')).toEqual({ lat: 51.5, lon: -0.1 });
			expect(locationText(blurPlace(home, '1km'))).toBe('51.51, -0.13');
		});

		it('leaves what holds no point alone, and reads an unknown choice as exact', () => {
			expect(blurPlace({ label: 'Somewhere' }, '1km')).toEqual({ label: 'Somewhere' });
			expect(precisionOf('1km')).toBe('1km');
			expect(precisionOf('weird')).toBe('exact');
			expect(precisionOf(undefined)).toBe('exact');
		});

		it('is chosen on the field and applied to its card summary', () => {
			const blurred = propertyFromField({
				key: 'where',
				label: 'Where',
				kind: 'location',
				required: false,
				options: [],
				subFields: [],
				meta: { precision: '1km' }
			} as never);
			const summary = locationSummary(
				blurPlace(home, precisionOf(blurred['x-menagerist']?.precision))
			);

			expect(summary).toBe('51.51, -0.13');
		});
	});

	describe('a file with rounded places', () => {
		const schema = (precision?: string) => ({
			properties: {
				stops: {
					type: 'array',
					items: { properties: { at: { 'x-menagerist': { kind: 'location', precision } } } }
				}
			}
		});
		const bundle = (part: object) => part as unknown as PresetBundle;

		it('is told apart by the precision of its types and its own fields', () => {
			expect(roundsPlaces(bundle({ item_types: [{ attributes_schema: schema('1km') }] }))).toBe(
				true
			);
			expect(roundsPlaces(bundle({ items: [{ extra_schema: schema('100m') }] }))).toBe(true);
			expect(
				roundsPlaces(bundle({ relationship_types: [{ attributes_schema: schema('10km') }] }))
			).toBe(true);
			expect(roundsPlaces(bundle({ item_types: [{ attributes_schema: schema() }] }))).toBe(false);
			expect(roundsPlaces(bundle({}))).toBe(false);
		});

		it.each(contract.precision)(
			'shows $value.lat at $precision as the server writes it',
			(entry) => {
				expect(blurPlace(entry.value, precisionOf(entry.precision))).toEqual(entry.shown);
			}
		);
	});
});

describe('a place with an outline', () => {
	const outline = [
		[
			[
				[0, 0],
				[1, 0],
				[1, 1],
				[0, 0]
			]
		]
	];
	const schema = {
		type: 'object',
		properties: {
			spot: {
				title: 'Spot',
				type: 'object',
				properties: { lat: { type: 'number' }, lon: { type: 'number' } },
				'x-menagerist': { kind: 'location' }
			}
		}
	} as unknown as AttributesSchema;

	it('keeps its outline through the edit form', () => {
		const stored = { spot: { lat: 0.5, lon: 0.7, area: outline } };

		const rows = attributesToRows(stored, schema);

		expect(areaOf(rows[0].value)).toEqual(outline);
		expect(rowsToAttributes(rows, schema)).toEqual(stored);
	});

	it('draws nothing that is not an outline', () => {
		for (const area of [undefined, '', 'text', [], [[[[1]]]], [[[['a', 'b']]]], 3]) {
			expect(areaOf({ lat: 0, lon: 0, area })).toBeNull();
		}
		expect(areaOf(null)).toBeNull();
	});
});

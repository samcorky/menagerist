import { describe, it, expect } from 'vitest';
import { allDescriptors } from '../src/lib/field-types/index';
import { fieldChips, flagsFor, setFlag, QUICK_CAPTURE_KINDS } from '../src/lib/field-flags';
import { fieldFromProperty, propertyFromField } from '../src/lib/field-types/registry';
import type { EditorField } from '../src/lib/schema-types';

const textField: EditorField = {
	key: 'isbn',
	label: 'ISBN',
	kind: 'text',
	required: false,
	options: [],
	subFields: []
};

describe('flagsFor', () => {
	it('offers quick capture on one-line kinds', () => {
		for (const kind of ['text', 'rating', 'multichoice']) {
			expect(flagsFor(kind).map((f) => f.member)).toContain('capture');
		}
	});

	it('offers nothing on kinds that need more room', () => {
		for (const kind of ['longtext', 'group', 'list', 'checklist', 'cron', 'opaque', 'timezone']) {
			expect(flagsFor(kind).map((f) => f.member)).not.toContain('capture');
		}
	});

	it('offers hiding on the item page for any kind with something to show, but not settings', () => {
		for (const kind of ['text', 'longtext', 'group', 'computed', 'progress']) {
			expect(flagsFor(kind).map((f) => f.member)).toContain('hide_in_view');
		}
		for (const kind of ['media', 'cron', 'timezone', 'opaque']) {
			expect(flagsFor(kind).map((f) => f.member)).not.toContain('hide_in_view');
		}
	});

	it('names the hidden field on its chip', () => {
		const hidden = setFlag(textField, 'hide_in_view', true);
		expect(fieldChips(hidden)).toContain('Hidden on the page');
	});

	it('lists the fourteen one-line kinds, all registered', () => {
		expect(QUICK_CAPTURE_KINDS.size).toBe(15);
		const registered = allDescriptors().map((d) => d.kind);
		for (const kind of QUICK_CAPTURE_KINDS) expect(registered).toContain(kind);
	});
});

describe('setFlag', () => {
	it('sets the member when switched on', () => {
		expect(setFlag(textField, 'capture', true).meta?.capture).toBe(true);
	});

	it('removes the member rather than writing false', () => {
		const on = setFlag(textField, 'capture', true);
		expect(setFlag(on, 'capture', false).meta).not.toHaveProperty('capture');
	});

	it('survives a round trip through the schema', () => {
		const prop = propertyFromField(setFlag(textField, 'capture', true));
		expect(fieldFromProperty('isbn', prop, false).meta?.capture).toBe(true);
	});
});

describe('fieldChips', () => {
	it('names what is switched on, Required first', () => {
		const field = setFlag({ ...textField, required: true }, 'capture', true);
		expect(fieldChips(field)).toEqual(['Required', 'Quick capture']);
	});

	it('ignores a flag the kind no longer offers', () => {
		const field = { ...setFlag(textField, 'capture', true), kind: 'longtext' };
		expect(fieldChips(field)).toEqual([]);
	});
});

describe('the barcode flag', () => {
	it('is offered on text fields only', () => {
		const members = (kind: string) => flagsFor(kind).map((f) => f.member);
		expect(members('text')).toContain('barcode');
		expect(members('number')).not.toContain('barcode');
	});

	it('shows as a Barcodes chip', () => {
		const field = setFlag(textField, 'barcode', true);
		expect(fieldChips(field)).toEqual(['Barcodes']);
	});
});

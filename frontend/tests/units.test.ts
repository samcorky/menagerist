import { describe, it, expect } from 'vitest';
import contract from '$shared/contracts/units.json';
import { normaliseQuantity, toBase, unitList } from '../src/lib/field-types/units/units';

// The same file is read by backend/tests/shared_kernel/test_units.py.

describe.each(Object.entries(contract.lists))('%s units', (name, cases) => {
	const units = unitList(name) ?? [];

	it('has the list', () => {
		expect(units.length).toBeGreaterThan(1);
		expect(units[0].factor).toBe(1);
	});

	it.each(cases.accepts)('reads "$text"', ({ text, normalised, base }) => {
		expect(normaliseQuantity(text, units)).toBe(normalised);
		if (base !== undefined) expect(toBase(text, units)).toBe(base);
	});

	it.each(cases.rejects)('refuses "%s"', (text) => {
		expect(normaliseQuantity(text, units)).toBeNull();
		expect(toBase(text, units)).toBeNull();
	});
});

describe('unitList', () => {
	it('is undefined for a name that is not shipped', () => {
		expect(unitList('parsecs')).toBeUndefined();
		expect(unitList(undefined)).toBeUndefined();
	});
});

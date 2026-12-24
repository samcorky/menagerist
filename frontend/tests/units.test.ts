import { describe, it, expect } from 'vitest';
import contract from '$shared/contracts/units.json';
import { normaliseQuantity, toBase, unitList } from '../src/lib/field-types/units/units';

// The same file is read by backend/tests/shared_kernel/test_units.py.

type Cases = {
	accepts: { text: string; normalised: string; base?: number }[];
	rejects: string[];
	no_base?: string[];
};

describe.each(Object.entries(contract.lists as Record<string, Cases>))(
	'%s units',
	(name, cases) => {
		const units = unitList(name) ?? [];

		it('has the list', () => {
			expect(units.length).toBeGreaterThan(1);
			expect([1, undefined]).toContain(units[0].factor);
		});

		it.each(cases.accepts)('reads "$text"', ({ text, normalised, base }) => {
			expect(normaliseQuantity(text, units)).toBe(normalised);
			if (base !== undefined) expect(toBase(text, units)).toBe(base);
		});

		it.each(cases.no_base ?? [])('reads "%s" but has no base value', (text) => {
			expect(normaliseQuantity(text, units)).not.toBeNull();
			expect(toBase(text, units)).toBeNull();
		});

		it.each(cases.rejects)('refuses "%s"', (text) => {
			expect(normaliseQuantity(text, units)).toBeNull();
			expect(toBase(text, units)).toBeNull();
		});
	}
);

describe('unitList', () => {
	it('is undefined for a name that is not shipped', () => {
		expect(unitList('parsecs')).toBeUndefined();
		expect(unitList(undefined)).toBeUndefined();
	});
});

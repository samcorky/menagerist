import { describe, expect, it } from 'vitest';
import contract from '$shared/contracts/aggregate-functions.json';
import operators from '$shared/contracts/query-operators.json';
import { chosenFromSetting } from '$lib/home-totals';
import { functionsFor } from '$lib/totals';

const OFFERED = ['sum', 'avg', 'min', 'max', 'missing'] as const;
// `count` and `distinct` read other kinds too, but are offered only for places.
const PLACES_ONLY = ['count', 'distinct'] as const;
const functions = contract.functions as Record<string, string[] | null>;

describe('aggregate functions contract', () => {
	it('offers each kind exactly the functions the server accepts for it', () => {
		for (const kind of Object.keys(operators)) {
			const accepted: string[] = OFFERED.filter((fn) => functions[fn]?.includes(kind));
			if (kind === 'location') accepted.push(...PLACES_ONLY);
			expect([...functionsFor(kind)].sort(), kind).toEqual([...accepted].sort());
		}
	});

	it('never offers a function the contract does not list', () => {
		for (const kind of Object.keys(operators)) {
			for (const fn of functionsFor(kind)) expect(fn in functions, fn).toBe(true);
		}
	});

	it('keeps every valid measure in Home setting, as it was written', () => {
		const setting = { automatic: false, measures: contract.valid };
		expect(chosenFromSetting(setting)).toEqual(contract.valid);
	});

	it('leaves out a measure whose function the contract does not know', () => {
		for (const { measure, frontend_drops } of contract.invalid) {
			if (frontend_drops !== true) continue;
			expect(chosenFromSetting({ automatic: false, measures: [measure] })).toEqual([]);
		}
	});
});

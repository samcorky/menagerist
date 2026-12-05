import { describe, expect, it } from 'vitest';
import { choiceRows, withChoice, withoutChoice } from '../src/lib/choice-offers';

const offer = (value: string, provider = 'a', target = 'genres') => ({
	provider,
	source_field: 'genres',
	target,
	value
});

describe('choiceRows', () => {
	it('lists each value once, whoever gives it, none added', () => {
		const rows = choiceRows([offer('Western'), offer('western', 'b'), offer('Noir')], []);

		expect(rows.map((r) => [r.value, r.providers, r.added])).toEqual([
			['Noir', ['a'], false],
			['Western', ['a', 'b'], false]
		]);
	});

	it('keeps an added choice in its place once the server stops offering it', () => {
		const rows = choiceRows([offer('Noir')], [{ target: 'genres', value: 'Western' }]);

		expect(rows.map((r) => [r.value, r.added])).toEqual([
			['Noir', false],
			['Western', true]
		]);
	});
});

describe('adding and taking back', () => {
	const western = { target: 'genres', value: 'Western' };

	it('adds a choice once', () => {
		expect(withChoice(withChoice([], western), western)).toEqual([western]);
	});

	it('takes back only that one', () => {
		const noir = { target: 'genres', value: 'Noir' };
		expect(withoutChoice([western, noir], western)).toEqual([noir]);
	});
});

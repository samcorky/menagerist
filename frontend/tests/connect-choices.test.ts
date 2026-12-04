import { describe, expect, it } from 'vitest';
import type { EdgeTypeResponse } from '../src/lib/api/client';
import { choiceNamed, connectionChoices, matchingChoices } from '../src/lib/capture-connection';

const signed = {
	slug: 'signed',
	label: 'Signed',
	reverse_label: 'Signed by',
	source_types: ['person'],
	target_types: ['signature']
} as unknown as EdgeTypeResponse;
const related = {
	slug: 'related',
	label: 'Related to',
	reverse_label: null,
	source_types: [],
	target_types: []
} as unknown as EdgeTypeResponse;
const types = [signed, related];

describe('the connect box on an item', () => {
	it('offers a signature the reverse reading, with a person at the other end', () => {
		const choices = connectionChoices(types, 'signature');

		expect(choices.map((c) => [c.label, c.reverse, c.pickedTypes])).toEqual([
			['Signed by', true, ['person']],
			['Related to', false, []]
		]);
	});

	it('matches what is typed against either name of the reading', () => {
		const choices = connectionChoices(types, 'signature');

		expect(matchingChoices(choices, 'signed b', []).map((c) => c.label)).toEqual(['Signed by']);
		expect(matchingChoices(choices, '', []).map((c) => c.label)).toHaveLength(2);
	});

	it('leaves out a reading that does not allow an item already picked', () => {
		const choices = connectionChoices(types, 'signature');

		expect(matchingChoices(choices, '', ['poster']).map((c) => c.label)).toEqual(['Related to']);
	});

	it('knows a reading typed out in full, whatever its case', () => {
		const choices = connectionChoices(types, 'signature');

		expect(choiceNamed(choices, ' signed BY ')?.key).toBe('signed:reverse');
		expect(choiceNamed(choices, 'Signed')).toBeUndefined();
	});
});

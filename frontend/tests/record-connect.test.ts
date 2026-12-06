import { describe, expect, it } from 'vitest';
import type { EdgeTypeResponse } from '$lib/api/client';
import { connectedTo, soleItem, waysToConnect } from '$lib/record-connect';

const type = (over: Partial<EdgeTypeResponse>): EdgeTypeResponse =>
	({
		slug: 'stars',
		label: 'Stars',
		reverse_label: 'Stars in',
		source_types: ['film'],
		target_types: ['person'],
		...over
	}) as EdgeTypeResponse;

describe('soleItem', () => {
	it('is the item when the record is exactly one', () => {
		expect(soleItem(['a'])).toBe('a');
	});

	it('is nothing for none, or for two copies where it is not clear which', () => {
		expect(soleItem([])).toBeNull();
		expect(soleItem(['a', 'b'])).toBeNull();
	});
});

describe('connectedTo', () => {
	it('lists the other end of every connection the item is on', () => {
		const edges = [
			{ source_id: 'me', target_id: 'a' },
			{ source_id: 'b', target_id: 'me' },
			{ source_id: 'c', target_id: 'd' }
		];
		expect([...connectedTo(edges, 'me')].sort()).toEqual(['a', 'b']);
	});
});

describe('waysToConnect', () => {
	const film = { id: 'f', type: 'film' };
	const person = { id: 'p', type: 'person' };

	it('words a connection from the start of it as its label', () => {
		expect(waysToConnect([type({})], film, person)).toEqual([
			{ slug: 'stars', label: 'Stars', sourceId: 'f', targetId: 'p' }
		]);
	});

	it('words one the page is the end of by its reverse label, from the other item', () => {
		expect(waysToConnect([type({})], person, film)).toEqual([
			{ slug: 'stars', label: 'Stars in', sourceId: 'f', targetId: 'p' }
		]);
	});

	it('falls back to the label when a connection has no reverse', () => {
		const [way] = waysToConnect([type({ reverse_label: null })], person, film);
		expect(way.label).toBe('Stars');
	});

	it('leaves out a connection the two items cannot have', () => {
		expect(waysToConnect([type({ source_types: ['book'] })], film, person)).toEqual([]);
	});

	it('offers a connection with no limits either way, from the page item', () => {
		const open = type({ slug: 'related', label: 'Related to', source_types: [], target_types: [] });
		expect(waysToConnect([open], film, person)[0]).toMatchObject({ sourceId: 'f', targetId: 'p' });
	});
});

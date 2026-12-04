import { describe, expect, it } from 'vitest';
import { groupConnections } from '$lib/connection-groups';

const ME = 'poster';
const edge = (id: string, type: string, source: string, target: string) => ({
	id,
	type,
	source_id: source,
	target_id: target
});
const types = [
	{ slug: 'signed', label: 'Signed by', reverse_label: 'Signed' },
	{ slug: 'on', label: 'On', reverse_label: 'Has on it' }
];

describe('groupConnections', () => {
	it('groups by relationship and direction, in the order the relationship types are listed', () => {
		const groups = groupConnections(
			[
				edge('e1', 'on', ME, 'frame'),
				edge('e2', 'signed', ME, 'val'),
				edge('e3', 'signed', 'stub', ME),
				edge('e4', 'signed', ME, 'lucy')
			],
			ME,
			types
		);

		expect(groups.map((g) => [g.label, g.outgoing, g.edges.map((e) => e.id)])).toEqual([
			['Signed by', true, ['e2', 'e4']],
			['Signed', false, ['e3']],
			['On', true, ['e1']]
		]);
		expect(groups[0]).toMatchObject({ key: 'signed:out', slug: 'signed' });
	});

	it('reads an incoming connection with no reverse name by its own name', () => {
		const groups = groupConnections([edge('e1', 'on', 'frame', ME)], ME, [
			{ slug: 'on', label: 'On', reverse_label: null }
		]);
		expect(groups[0].label).toBe('On');
	});

	it('puts a relationship that is not loaded last, named by its slug', () => {
		const groups = groupConnections(
			[edge('e1', 'mystery', ME, 'x'), edge('e2', 'on', ME, 'y')],
			ME,
			types
		);
		expect(groups.map((g) => g.label)).toEqual(['On', 'mystery']);
	});
});

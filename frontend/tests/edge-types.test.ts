import { describe, expect, it } from 'vitest';
import { asApplied, familyLabel, inFamilyOrder, subtypesOf } from '$lib/edge-types';
import { familySections, groupConnections } from '$lib/connection-groups';
import { connectionChoices, choiceText, matchingChoices } from '$lib/capture-connection';
import type { EdgeTypeResponse } from '$lib/api/client';

const kind = (slug: string, label: string, over: Partial<EdgeTypeResponse> = {}) =>
	({
		slug,
		label,
		reverse_label: null,
		directional: true,
		parent: null,
		source_types: [],
		target_types: [],
		attributes_schema: null,
		...over
	}) as EdgeTypeResponse;

const family = kind('family', 'Family', { directional: false });
const parentOf = kind('parent-of', 'Parent of', { parent: 'family' });
const knows = kind('knows', 'Knows');
const partner = kind('partner-of', 'Partner of', { parent: 'family', directional: false });
const types = [parentOf, knows, family, partner];

describe('connection families', () => {
	it('names a subtype after its parent, and leaves others alone', () => {
		expect(familyLabel(parentOf, types)).toBe('Family › Parent of');
		expect(familyLabel(knows, types)).toBe('Knows');
		expect(familyLabel(kind('lost', 'Lost', { parent: 'gone' }), types)).toBe('Lost');
	});

	it('keeps a family together, the parent first, where the first of it was listed', () => {
		expect(inFamilyOrder(types).map((t) => t.slug)).toEqual([
			'family',
			'parent-of',
			'partner-of',
			'knows'
		]);
	});

	it('lists the subtypes of a type', () => {
		expect(subtypesOf('family', types).map((t) => t.slug)).toEqual(['parent-of', 'partner-of']);
		expect(subtypesOf('knows', types)).toEqual([]);
	});

	it('applies what a subtype inherits to its limits and fields', () => {
		const schema = { type: 'object', properties: { since: { type: 'string' } } };
		const [applied] = asApplied([
			kind('sibling-of', 'Sibling of', {
				parent: 'family',
				effective_schema: schema,
				effective_source_types: ['person'],
				effective_target_types: []
			})
		]);

		expect(applied.attributes_schema).toEqual(schema);
		expect(applied.source_types).toEqual(['person']);
		expect(asApplied([knows])[0].source_types).toEqual([]);
	});

	it('offers each reading under its family, and finds it by the family name', () => {
		const choices = connectionChoices(types);

		expect(choices.map(choiceText).slice(0, 3)).toEqual([
			'Family',
			'Family › Parent of',
			'Family › Parent of (other way round)'
		]);
		expect(matchingChoices(choices, 'family', []).map((c) => c.typeSlug)).not.toContain('knows');
	});
});

describe('familySections', () => {
	const edge = (id: string, type: string) => ({
		id,
		type,
		source_id: 'me',
		target_id: id
	});

	it('gathers a family under its parent, and leaves other groups on their own', () => {
		const groups = groupConnections(
			[edge('a', 'parent-of'), edge('b', 'knows'), edge('c', 'partner-of'), edge('d', 'family')],
			'me',
			types
		);

		const sections = familySections(groups, types);

		expect(sections.map((s) => [s.title, s.count, s.groups.map((g) => g.slug)])).toEqual([
			['Family', 3, ['parent-of', 'family', 'partner-of']],
			[null, 1, ['knows']]
		]);
	});

	it('gives a parent used alone no section of its own', () => {
		const sections = familySections(groupConnections([edge('d', 'family')], 'me', types), types);

		expect(sections.map((s) => s.title)).toEqual([null]);
	});
});

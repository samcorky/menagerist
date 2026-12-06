import { describe, expect, it } from 'vitest';
import '../src/lib/field-types';
import { sourcesRequest } from '../src/lib/enrich-from';
import type { JsonSchemaProperty } from '../src/lib/schema-types';
import { forgetMapping, mappingTargets, setMapping } from '../src/lib/saved-mappings';

const row = (provider: string, mapping: Record<string, string>) => ({
	provider,
	kind: 'person',
	mapping,
	fieldRank: {},
	enabled: true
});
const text = (title: string, meta = {}): JsonSchemaProperty => ({
	type: 'string',
	title,
	'x-menagerist': { kind: 'text', ...meta }
});

describe('mappingTargets', () => {
	it('offers what every item has, then the type and parent fields', () => {
		const targets = mappingTargets(
			{ properties: { born: text('Born') } },
			{ properties: { home: text('Home') } }
		);
		expect(targets).toEqual([
			{ key: 'name', label: 'Name' },
			{ key: 'description', label: 'Description' },
			{ key: 'tags', label: 'Tags' },
			{ key: 'home', label: 'Home' },
			{ key: 'born', label: 'Born' }
		]);
	});

	it('leaves out archived fields and kinds a source cannot fill', () => {
		const targets = mappingTargets(
			{
				properties: {
					old: text('Old', { archived: true }),
					seen: { type: 'boolean', title: 'Seen' }
				}
			},
			null
		);
		expect(targets.map((t) => t.key)).toEqual(['name', 'description', 'tags']);
	});
});

describe('changing saved mappings', () => {
	const rows = [row('wikidata', { birth_date: 'born', aliases: 'aka' }), row('tmdb', {})];

	it('sends one field elsewhere without touching the rest', () => {
		const changed = setMapping(rows, 'wikidata', 'birth_date', 'home');
		expect(changed[0].mapping).toEqual({ birth_date: 'home', aliases: 'aka' });
		expect(rows[0].mapping.birth_date).toBe('born');
	});

	it('forgets one', () => {
		expect(forgetMapping(rows, 'wikidata', 'aliases')[0].mapping).toEqual({ birth_date: 'born' });
	});

	it('does not save a mapping to a field the type no longer has', () => {
		const request = sourcesRequest(
			[row('wikidata', { a: 'born', b: 'gone', c: 'tags' })],
			new Set(['born'])
		);
		expect(request.sources[0].mapping).toEqual({ a: 'born', c: 'tags' });
	});
});

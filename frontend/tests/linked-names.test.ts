import { describe, it, expect } from 'vitest';
import {
	createOffers,
	endsOf,
	itemsNaming,
	linkNames,
	severalNamed,
	suggestedNames,
	withDismissed,
	tellApart,
	namesIn,
	typesToLookIn,
	waysToConnect
} from '../src/lib/linked-names';

const writtenBy = { source_types: ['book'], target_types: ['author'] };
const publishedBy = { source_types: ['book'], target_types: ['publisher'] };

describe('typesToLookIn', () => {
	it('takes the far end of every connection type that has the item type at one end', () => {
		expect(typesToLookIn('book', [writtenBy, publishedBy]).sort()).toEqual(['author', 'publisher']);
	});

	it('also reads a connection type from its other end', () => {
		expect(typesToLookIn('author', [writtenBy])).toEqual(['book']);
	});

	it('offers nothing from a connection type with no limit at either end', () => {
		expect(typesToLookIn('book', [{ source_types: [], target_types: [] }])).toEqual([]);
	});

	it('looks for the limited end where the item’s own end is open', () => {
		const openFrom = { source_types: [], target_types: ['person'] };

		expect(typesToLookIn('book', [openFrom])).toEqual(['person']);
		expect(typesToLookIn(null, [openFrom])).toEqual(['person']);
		// A person may sit at the open end too, so a person's page looks for people.
		expect(typesToLookIn('person', [openFrom])).toEqual(['person']);
	});

	it('ignores connection types the item type does not fit, and an untyped item', () => {
		expect(typesToLookIn('film', [writtenBy])).toEqual([]);
		expect(typesToLookIn(null, [writtenBy])).toEqual([]);
	});

	it('lets a subtype use the connection types of its parent', () => {
		expect(typesToLookIn('novel', [writtenBy], new Map([['novel', 'book']]))).toEqual(['author']);
	});
});

describe('namesIn', () => {
	it('reads a text value as one name and a list as one per entry', () => {
		expect(namesIn('text', ' Roald Dahl ')).toEqual(['Roald Dahl']);
		expect(namesIn('list', ['Reuben Shepherd', ' ', 'Nyla Rae Shepherd'])).toEqual([
			'Reuben Shepherd',
			'Nyla Rae Shepherd'
		]);
	});

	it('reads nothing from other kinds, empty text or a sentence', () => {
		expect(namesIn('number', 3)).toEqual([]);
		expect(namesIn('longtext', 'Roald Dahl')).toEqual([]);
		expect(namesIn('text', '')).toEqual([]);
		expect(namesIn('text', 'x'.repeat(81))).toEqual([]);
		expect(namesIn('list', 'not a list')).toEqual([]);
	});
});

describe('linkNames', () => {
	const dahl = { id: 'a1', name: 'Roald Dahl', type: 'author' };
	const hasLink = (found: Map<string, unknown>, key: string) => found.has(key);

	it('matches a name to the one item of that name, ignoring case and accents', () => {
		const found = linkNames(
			['roald dahl', 'Zoë'],
			[dahl, { id: 'a2', name: 'Zoe', type: 'author' }],
			['author'],
			'me'
		);
		expect(found.get('roald dahl')).toBe(dahl);
		expect(found.get('zoe')?.id).toBe('a2');
	});

	it('counts an item that several searches returned once', () => {
		expect(linkNames(['Roald Dahl'], [dahl, dahl], ['author'], 'me').get('roald dahl')).toBe(dahl);
	});

	it('leaves out a name that is no item or is several', () => {
		const twin = { ...dahl, id: 'a3' };
		expect(hasLink(linkNames(['Nobody'], [dahl], ['author'], 'me'), 'nobody')).toBe(false);
		expect(linkNames(['Roald Dahl'], [dahl, twin], ['author'], 'me').size).toBe(0);
	});

	it('counts only items of the types looked in, and never the item itself', () => {
		const film = { id: 'f1', name: 'Roald Dahl', type: 'film' };
		expect(linkNames(['Roald Dahl'], [film], ['author'], 'me').size).toBe(0);
		expect(linkNames(['Roald Dahl'], [dahl], ['author'], 'a1').size).toBe(0);
		expect(linkNames(['Roald Dahl'], [dahl], [], 'me').size).toBe(0);
	});
});

describe('severalNamed', () => {
	const dahl = { id: 'a1', name: 'Roald Dahl', type: 'author' };
	const twin = { ...dahl, id: 'a3' };

	it('gives a name that is two items or more, each once', () => {
		const found = severalNamed(['roald dahl'], [dahl, twin, dahl], ['author'], 'me');

		expect(found.get('roald dahl')?.map((item) => item.id)).toEqual(['a1', 'a3']);
	});

	it('leaves out a name that is one item, none, or only the item itself and one other', () => {
		expect(severalNamed(['Roald Dahl'], [dahl], ['author'], 'me').size).toBe(0);
		expect(severalNamed(['Nobody'], [dahl, twin], ['author'], 'me').size).toBe(0);
		expect(severalNamed(['Roald Dahl'], [dahl, twin], ['author'], 'a1').size).toBe(0);
	});
});

describe('tellApart', () => {
	const added = () => '2 days ago';

	it('gives the type and the description', () => {
		const item = { id: '1', name: 'Sam', description: ' The singer ', created_at: 'x' };

		expect(tellApart(item, 'Person', added)).toBe('Person · The singer');
	});

	it('says when it was added where there is no description', () => {
		expect(tellApart({ id: '1', name: 'Sam', created_at: 'x' }, 'Person', added)).toBe(
			'Person · Added 2 days ago'
		);
		expect(tellApart({ id: '1', name: 'Sam' }, undefined, added)).toBe('');
	});
});

describe('suggestedNames', () => {
	const red = { id: 'c1', name: 'Red', type: 'colour' };
	const none = new Set<string>();

	it('suggests every item of a name, of any type, but not the item itself', () => {
		expect(suggestedNames(['red'], [red], none, 'me', none).get('red')).toEqual([red]);
		expect(suggestedNames(['red'], [red], none, 'c1', none).size).toBe(0);
	});

	it('leaves out a name already linked, a turned-down match, a code and an address', () => {
		expect(suggestedNames(['Red'], [red], new Set(['red']), 'me', none).size).toBe(0);
		expect(suggestedNames(['Red'], [red], none, 'me', new Set(['me:c1'])).size).toBe(0);
		const codes = ['1984', 'https://example.org'];
		const items = codes.map((name, i) => ({ id: `${i}`, name }));
		expect(suggestedNames(codes, items, none, 'me', none).size).toBe(0);
	});
});

describe('withDismissed', () => {
	it('adds once and keeps only the newest', () => {
		expect(withDismissed(['a', 'b'], 'a')).toEqual(['b', 'a']);
		const full = Array.from({ length: 500 }, (_, i) => `${i}`);
		const next = withDismissed(full, 'new');
		expect([next.length, next[0], next.at(-1)]).toEqual([500, '1', 'new']);
	});
});

describe('waysToConnect', () => {
	const choice = (key: string, pickedTypes: string[], reverse = false) => ({
		key,
		typeSlug: key.split(':')[0],
		reverse,
		label: key.split(':')[0],
		pickedTypes
	});

	it('offers the choices whose far end allows the item, each as a way', () => {
		const ways = waysToConnect(
			[choice('wrote:forward', ['author']), choice('printed:forward', ['publisher'])],
			'author',
			false
		);
		expect(ways).toEqual([
			{ key: 'wrote:forward', label: 'wrote', typeSlug: 'wrote', reverse: false }
		]);
	});

	it('offers every way for a choice with no limit, and none once connected', () => {
		const choices = [choice('a:forward', []), choice('b:reverse', [], true)];
		expect(waysToConnect(choices, 'author', false)).toHaveLength(2);
		expect(waysToConnect(choices, 'author', true)).toEqual([]);
	});

	it('puts this item at the end the way says', () => {
		expect(endsOf(waysToConnect([choice('a:forward', [])], 'x', false)[0], 'me', 'them')).toEqual({
			source_id: 'me',
			target_id: 'them'
		});
		expect(
			endsOf(waysToConnect([choice('a:reverse', [], true)], 'x', false)[0], 'me', 'them')
		).toEqual({ source_id: 'them', target_id: 'me' });
	});
});

describe('itemsNaming', () => {
	const book = (id: string, attributes: Record<string, unknown>, type = 'book') => ({
		id,
		name: `Book ${id}`,
		type,
		attributes
	});

	it('finds the items that name it as a whole value or a whole list entry, ignoring case', () => {
		const found = itemsNaming(
			'Roald Dahl',
			[
				book('a', { writer: 'ROALD DAHL' }),
				book('b', { illustrators: ['Quentin Blake', 'roald dahl'] }),
				book('c', { writer: 'Roald Dahl and friends' })
			],
			['book'],
			'me'
		);
		expect(found.map((item) => item.id)).toEqual(['a', 'b']);
	});

	it('leaves out other types, the item itself, and gives nothing for no name or no types', () => {
		const items = [book('a', { w: 'Dahl' }, 'film'), book('me', { w: 'Dahl' })];
		expect(itemsNaming('Dahl', items, ['book'], 'me')).toEqual([]);
		expect(itemsNaming(' ', items, ['book'], 'x')).toEqual([]);
		expect(itemsNaming('Dahl', items, [], 'x')).toEqual([]);
	});

	it('counts an item once, however many fields name it', () => {
		const found = itemsNaming('Dahl', [book('a', { w: 'Dahl', x: ['Dahl'] })], ['book'], 'me');
		expect(found).toHaveLength(1);
	});
});

describe('createOffers', () => {
	const types = [
		{ slug: 'author', label: 'Author' },
		{ slug: 'publisher', label: 'Publisher' }
	];
	const reading = (key: string, pickedTypes: string[], reverse = false) => ({
		key,
		typeSlug: key.split(':')[0],
		reverse,
		label: key,
		pickedTypes
	});

	it('offers each type a connection names, with how it would connect', () => {
		const offers = createOffers(
			[reading('written-by:forward', ['author']), reading('published-by:forward', ['publisher'])],
			types
		);
		expect(offers.map((o) => [o.type, o.typeLabel, o.way.key])).toEqual([
			['author', 'Author', 'written-by:forward'],
			['publisher', 'Publisher', 'published-by:forward']
		]);
	});

	it('offers one type once per way it can connect', () => {
		const offers = createOffers(
			[reading('wrote:forward', ['author']), reading('edited:forward', ['author'])],
			types
		);
		expect(offers.map((o) => o.way.key)).toEqual(['wrote:forward', 'edited:forward']);
	});

	it('offers nothing where the far end is open to any type', () => {
		expect(createOffers([reading('related:forward', [])], types)).toEqual([]);
	});

	it('skips a type that no longer exists', () => {
		expect(createOffers([reading('written-by:forward', ['gone'])], types)).toEqual([]);
	});
});

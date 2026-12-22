import { beforeEach, describe, expect, it, vi } from 'vitest';

const listNodes = vi.fn();
vi.mock('$lib/api/client', () => ({ listNodes }));

const { findNamesake, findSimilar, looksLike } = await import('../src/lib/namesake');

const item = (id: string, name: string) => ({ id, name });

describe('findNamesake', () => {
	beforeEach(() => listNodes.mockReset());

	it('finds the item of the type called exactly this, ignoring case and accents', async () => {
		listNodes.mockResolvedValue({ data: [item('1', 'Dune Messiah'), item('2', 'Dûne')] });
		expect(await findNamesake('book', ' dune ')).toEqual(item('2', 'Dûne'));
		expect(listNodes).toHaveBeenCalledWith({ query: { type: 'book', q: 'dune', limit: 50 } });
	});

	it('ignores a name that only contains the words', async () => {
		listNodes.mockResolvedValue({ data: [item('1', 'Dune Messiah')] });
		expect(await findNamesake('book', 'Dune')).toBeNull();
	});

	it('asks nothing without a type or a name, and shrugs off a failed read', async () => {
		expect(await findNamesake('', 'Dune')).toBeNull();
		expect(await findNamesake('book', '  ')).toBeNull();
		expect(listNodes).not.toHaveBeenCalled();
		listNodes.mockResolvedValue({ error: {} });
		expect(await findNamesake('book', 'Dune')).toBeNull();
	});
});

describe('looksLike', () => {
	it('accepts a name a typo away, ignoring case and accents', () => {
		expect(looksLike('The Hobbit', 'hobit')).toBe(true);
		expect(looksLike('Café Society', 'cafe societi')).toBe(true);
	});

	it('refuses a name with little in common', () => {
		expect(looksLike('Foundation', 'dune hunter')).toBe(false);
		expect(looksLike('Anything', '  ')).toBe(false);
	});
});

describe('findSimilar', () => {
	beforeEach(() => listNodes.mockReset());

	it('prefers an exact namesake', async () => {
		listNodes.mockResolvedValue({ data: [item('1', 'Dunes'), item('2', 'Dune')] });
		expect(await findSimilar('book', 'dune')).toEqual({ item: item('2', 'Dune'), exact: true });
	});

	it('falls back to a name a typo away', async () => {
		listNodes.mockResolvedValue({ data: [item('1', 'The Hobbit')] });
		expect(await findSimilar('book', 'hobit')).toEqual({
			item: item('1', 'The Hobbit'),
			exact: false
		});
	});

	it('does not call a longer name, or an unrelated match, a lookalike', async () => {
		listNodes.mockResolvedValue({
			data: [item('1', 'Dune Messiah'), item('2', 'Foundation')]
		});
		expect(await findSimilar('book', 'Dune')).toBeNull();
	});

	it('asks nothing without a type or a name, and shrugs off a failed read', async () => {
		expect(await findSimilar('', 'Dune')).toBeNull();
		expect(await findSimilar('book', ' ')).toBeNull();
		listNodes.mockResolvedValue({ error: {} });
		expect(await findSimilar('book', 'Dune')).toBeNull();
	});
});

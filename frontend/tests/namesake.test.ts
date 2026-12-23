import { beforeEach, describe, expect, it, vi } from 'vitest';

const listNodes = vi.fn();
vi.mock('$lib/api/client', () => ({ listNodes }));

const { findNamesake } = await import('../src/lib/namesake');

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

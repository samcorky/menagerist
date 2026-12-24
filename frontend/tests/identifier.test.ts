import { beforeEach, describe, expect, it, vi } from 'vitest';

const listNodes = vi.fn();
vi.mock('$lib/api/client', () => ({ listNodes }));

const { findByIdentifier, identifyingFields, suggestIdentifier } =
	await import('../src/lib/identifier');

const text = (key: string, meta: Record<string, unknown> = {}) => ({
	key,
	label: key.toUpperCase(),
	kind: 'text',
	required: false,
	meta
});

const schema = (props: Record<string, Record<string, unknown>>) => ({
	type: 'object',
	properties: Object.fromEntries(
		Object.entries(props).map(([key, meta]) => [
			key,
			{ type: 'string', title: key.toUpperCase(), 'x-menagerist': { kind: 'text', ...meta } }
		])
	)
});

describe('identifyingFields', () => {
	it('lists the text fields the type marks, in order, leaving archived ones out', () => {
		const found = identifyingFields(
			schema({
				isbn: { identifies: true },
				title: {},
				serial: { identifies: true },
				old: { identifies: true, archived: true }
			}) as never
		);
		expect(found.map((f) => f.key)).toEqual(['isbn', 'serial']);
	});

	it('is empty without a schema', () => {
		expect(identifyingFields(null)).toEqual([]);
	});
});

describe('suggestIdentifier', () => {
	it('suggests the first barcode field when nothing identifies the item', () => {
		expect(suggestIdentifier([text('title'), text('code', { barcode: true })] as never)?.key).toBe(
			'code'
		);
	});

	it('suggests nothing once a field identifies, or when no field takes barcodes', () => {
		expect(
			suggestIdentifier([
				text('code', { barcode: true }),
				text('isbn', { identifies: true })
			] as never)
		).toBeNull();
		expect(suggestIdentifier([text('title')] as never)).toBeNull();
	});
});

describe('findByIdentifier', () => {
	beforeEach(() => listNodes.mockReset());

	it('finds another item holding exactly the value, ignoring case and spaces', async () => {
		listNodes.mockResolvedValue({
			data: [
				{ id: '1', name: 'A', attributes: { isbn: '9780441172719x' } },
				{ id: '2', name: 'Dune', attributes: { isbn: ' 978-ABC ' } }
			]
		});
		expect((await findByIdentifier('book', 'isbn', '978-abc'))?.id).toBe('2');
		expect(listNodes).toHaveBeenCalledWith({ query: { type: 'book', q: '978-abc', limit: 50 } });
	});

	it('skips the item being edited, and a value that is only contained', async () => {
		listNodes.mockResolvedValue({ data: [{ id: '1', name: 'A', attributes: { isbn: '123' } }] });
		expect(await findByIdentifier('book', 'isbn', '123', '1')).toBeNull();
		expect(await findByIdentifier('book', 'isbn', '12')).toBeNull();
	});

	it('asks nothing without a type or a value, and shrugs off a failed read', async () => {
		expect(await findByIdentifier('', 'isbn', '1')).toBeNull();
		expect(await findByIdentifier('book', 'isbn', ' ')).toBeNull();
		expect(listNodes).not.toHaveBeenCalled();
		listNodes.mockResolvedValue({ error: {} });
		expect(await findByIdentifier('book', 'isbn', '1')).toBeNull();
	});
});

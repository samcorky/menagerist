import { describe, expect, it, vi } from 'vitest';
import type { CandidateResponse, ItemSourceLinkResponse, NodeResponse } from '$lib/api/client';
import {
	createItemsFromRecords,
	madeItems,
	outcomeSummary,
	type CreateCalls
} from '$lib/create-from-records';

const record = (id: string, title: string): CandidateResponse => ({
	external_id: id,
	title,
	details: [],
	image_url: null,
	url: null
});
const item = (id: string, name: string) => ({ id, name }) as NodeResponse;
const link = {
	external_id: '1',
	kind: 'movie',
	fetched_at: '2026-12-01T00:00:00Z'
} as ItemSourceLinkResponse;
const online = new Response(null, { status: 200 });
const refused = (detail: string) => ({
	error: { detail },
	response: new Response(null, { status: 400 })
});

function api(overrides: Partial<CreateCalls> = {}): CreateCalls {
	let n = 0;
	return {
		create: vi.fn(async (body) => ({ data: item(`item-${++n}`, body.name), response: online })),
		link: vi.fn(async () => ({ data: link, response: online })),
		...overrides
	};
}

describe('createItemsFromRecords', () => {
	it('makes an item named after each record, in the type, and matches it to the record', async () => {
		const calls = api();

		const outcomes = await createItemsFromRecords(
			[record('105', 'Back to the Future'), record('165', 'Part II')],
			'tmdb',
			'film',
			calls
		);

		expect(outcomes.map((o) => o.status)).toEqual(['created', 'created']);
		expect(calls.create).toHaveBeenNthCalledWith(1, { name: 'Back to the Future', type: 'film' });
		expect(calls.link).toHaveBeenNthCalledWith(1, 'item-1', 'tmdb', '105');
		expect(calls.link).toHaveBeenNthCalledWith(2, 'item-2', 'tmdb', '165');
	});

	it('does one record at a time, so the source is asked at its own rate', async () => {
		const order: string[] = [];
		const calls = api({
			create: vi.fn(async (body) => {
				order.push(`create ${body.name}`);
				return { data: item(`id-${body.name}`, body.name), response: online };
			}),
			link: vi.fn(async (_id, _provider, externalId) => {
				order.push(`link ${externalId}`);
				return { data: link, response: online };
			})
		});

		await createItemsFromRecords([record('1', 'A'), record('2', 'B')], 'tmdb', 'film', calls);

		expect(order).toEqual(['create A', 'link 1', 'create B', 'link 2']);
	});

	it('keeps an item that was made but could not be matched, and says so', async () => {
		const calls = api({ link: vi.fn(async () => refused('TMDB could not be reached.')) });

		const [outcome] = await createItemsFromRecords([record('1', 'A')], 'tmdb', 'film', calls);

		expect(outcome).toMatchObject({ status: 'unlinked', message: 'TMDB could not be reached.' });
		expect(madeItems([outcome]).map((i) => i.name)).toEqual(['A']);
	});

	it('goes on to the next record when one cannot be made', async () => {
		let n = 0;
		const calls = api({
			create: vi.fn(async (body) =>
				++n === 1
					? refused('The type has no such field.')
					: { data: item('item-2', body.name), response: online }
			)
		});

		const outcomes = await createItemsFromRecords(
			[record('1', 'A'), record('2', 'B')],
			'tmdb',
			'film',
			calls
		);

		expect(outcomes.map((o) => o.status)).toEqual(['failed', 'created']);
		expect(calls.link).toHaveBeenCalledTimes(1);
		expect(madeItems(outcomes).map((i) => i.name)).toEqual(['B']);
	});

	it('says the person is offline when there is no response, not that something went wrong', async () => {
		const calls = api({ create: vi.fn(async () => ({ error: new Error('x'), response: null })) });

		const [outcome] = await createItemsFromRecords([record('1', 'A')], 'tmdb', 'film', calls);

		expect(outcome.status).toBe('failed');
		expect('message' in outcome && outcome.message).toMatch(/offline/i);
	});

	it('makes nothing for no records', async () => {
		const calls = api();
		expect(await createItemsFromRecords([], 'tmdb', 'film', calls)).toEqual([]);
		expect(calls.create).not.toHaveBeenCalled();
	});
});

describe('outcomeSummary', () => {
	const created = (title: string) => ({
		status: 'created' as const,
		candidate: record('1', title),
		item: item('i', title)
	});

	it('names the one item added, or counts several', () => {
		expect(outcomeSummary([created('Dune')])).toEqual({ title: 'Added Dune', ok: true });
		expect(outcomeSummary([created('A'), created('B'), created('C')])).toEqual({
			title: 'Added 3 items',
			ok: true
		});
	});

	it('counts what was made, what was not matched and what was not made, with the first reason', () => {
		const summary = outcomeSummary([
			created('A'),
			{
				status: 'unlinked',
				candidate: record('2', 'B'),
				item: item('b', 'B'),
				message: 'No link.'
			},
			{ status: 'failed', candidate: record('3', 'C'), message: 'No type.' }
		]);

		expect(summary.ok).toBe(false);
		expect(summary.title).toBe(
			'1 added and matched, 1 added but not matched to its record, 1 not added'
		);
		expect(summary.description).toBe('No link.');
	});
});

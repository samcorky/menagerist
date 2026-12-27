import { beforeEach, describe, expect, it, vi } from 'vitest';
import names from '$shared/contracts/view-names.json';
import type {
	ConnectionsViewSetup,
	MapViewSetup,
	TimelineViewSetup,
	ViewResponse
} from '$lib/api/client';

const api = vi.hoisted(() => ({ createView: vi.fn(), getView: vi.fn(), updateView: vi.fn() }));
vi.mock('$lib/api/client', () => api);

import { DISPLAY } from '$lib/connections-map/display';
import {
	displayOf,
	isChanged,
	keepLook,
	keptLook,
	forgetLook,
	paramsOf,
	positionOf,
	readView,
	saveView,
	setupOf,
	updatedSetup,
	updateSetup,
	validateViewName
} from '$lib/saved-views';

const FILTER = {
	v: 1,
	where: { op: 'and', children: [{ kind: 'text', q: 'scott' }] },
	sort: []
};
const START = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10';
const MAP: MapViewSetup = {
	kind: 'map',
	q: 'alien',
	type: 'film',
	filter: FILTER,
	field: { key: 'filmed_at', sub_key: 'place' },
	position: { longitude: -0.5, latitude: 51.25, zoom: 9 }
};
const CONNECTIONS: ConnectionsViewSetup = {
	kind: 'connections',
	q: null,
	type: null,
	filter: null,
	start: START,
	steps: 2,
	connection: 'directed-by',
	as_list: true,
	display: {
		colour: true,
		icons: true,
		arrows: false,
		names: 'always',
		alone: false,
		by_size: false,
		size: 1.5,
		spacing: 1
	}
};
const TIMELINE: TimelineViewSetup = {
	kind: 'timeline',
	q: null,
	type: 'poster',
	filter: FILTER,
	field: { on: 'connection', key: 'signed_on', sub_key: '' },
	within: '2020s',
	oldest_first: true,
	connections: [
		{ type: 'at', outgoing: true },
		{ type: 'signed-by', outgoing: false }
	],
	lanes: {
		by: 'related',
		relationship: 'signed-by',
		direction: 'out',
		layout: 'one',
		order: 'own',
		shown: ['a', 'b'],
		most: 3,
		rest: false,
		none: true
	}
};
const nowhere = { display: DISPLAY, position: null };

describe('a setup and its address', () => {
	it('go one into the other and back', () => {
		const at = { display: DISPLAY, position: positionOf(MAP) };
		expect(setupOf('map', paramsOf(MAP), at)).toEqual(MAP);
		const drawn = { display: displayOf(CONNECTIONS), position: null };
		expect(setupOf('connections', paramsOf(CONNECTIONS), drawn)).toEqual(CONNECTIONS);
		expect(paramsOf(CONNECTIONS).toString()).toBe(
			`start=${START}&steps=2&connection=directed-by&view=list`
		);
	});

	it('leave out what is not there or makes no sense', () => {
		expect(paramsOf({ kind: 'map' }).toString()).toBe('');
		expect(paramsOf({ kind: 'connections', steps: 3 }).toString()).toBe('');
		const odd = new URLSearchParams('q=%20&f=broken&field=nothing&steps=9');
		expect(setupOf('map', odd, nowhere)).toEqual({
			kind: 'map',
			q: null,
			type: null,
			filter: null,
			field: null,
			position: null
		});
		expect(setupOf('connections', odd, nowhere)).toMatchObject({ start: null, steps: 1 });
	});

	it('keep a longitude on the globe however often the map went round', () => {
		const position = { lat: 10, lon: 545, zoom: 3 };
		const setup = setupOf('map', new URLSearchParams(), { display: DISPLAY, position });
		expect(setup).toMatchObject({ position: { longitude: -175, latitude: 10, zoom: 3 } });
	});

	it('draw a view the usual way where it does not say', () => {
		expect(displayOf({ kind: 'connections' })).toEqual(DISPLAY);
		expect(displayOf({ kind: 'connections', display: { icons: true, names: 'zoomed' } })).toEqual({
			...DISPLAY,
			icons: true
		});
	});
});

describe('whether a view was changed', () => {
	const as = (setup: MapViewSetup | ConnectionsViewSetup) => ({
		display: displayOf(setup),
		position: positionOf(setup)
	});

	it('is told by what it shows, not by the order it was stored in', () => {
		const stored = { ...MAP, filter: { sort: [], where: FILTER.where, v: 1 } };
		expect(isChanged(stored, paramsOf(MAP), as(MAP))).toBe(false);
		expect(isChanged(CONNECTIONS, paramsOf(CONNECTIONS), as(CONNECTIONS))).toBe(false);
		expect(isChanged(MAP, new URLSearchParams('q=alien'), as(MAP))).toBe(true);
	});

	it('is told by how it is drawn', () => {
		const display = { ...displayOf(CONNECTIONS), arrows: true };
		expect(isChanged(CONNECTIONS, paramsOf(CONNECTIONS), { display, position: null })).toBe(true);
	});

	it('is told by where the map is, only if that was saved', () => {
		const at = (lat: number, lon: number, zoom = 9) => ({
			display: DISPLAY,
			position: { lat, lon, zoom }
		});
		expect(isChanged(MAP, paramsOf(MAP), at(51.2501, -0.5001))).toBe(false);
		expect(isChanged(MAP, paramsOf(MAP), at(51.25, 359.5))).toBe(false);
		expect(isChanged(MAP, paramsOf(MAP), at(52, -0.5))).toBe(true);
		expect(isChanged(MAP, paramsOf(MAP), at(51.25, -0.5, 10))).toBe(true);
		const anywhere = { ...MAP, position: null };
		expect(isChanged(anywhere, paramsOf(MAP), at(10, 10))).toBe(false);
		expect(updatedSetup(anywhere, paramsOf(MAP), at(10, 10))).toMatchObject({ position: null });
		expect(updatedSetup(MAP, paramsOf(MAP), at(10, 10))).toMatchObject({
			position: { latitude: 10 }
		});
		// Maps may be turned off, or not there yet.
		expect(updatedSetup(MAP, paramsOf(MAP), nowhere)).toEqual(MAP);
	});
});

describe('how a view was left', () => {
	it('is kept until it is forgotten', () => {
		keepLook('v', { ...DISPLAY, arrows: true });
		expect(keptLook('v')?.arrows).toBe(true);
		forgetLook('v');
		expect(keptLook('v')).toBeNull();
	});
});

describe('saving and reading', () => {
	const view = { id: 'v', slug: 'films' } as ViewResponse;
	beforeEach(() => vi.resetAllMocks());

	it('trims the name, and asks for one that fits', async () => {
		api.createView.mockResolvedValue({ data: view });
		expect(await saveView('  Films ', MAP)).toBe(view);
		expect(api.createView).toHaveBeenCalledWith({ body: { name: 'Films', setup: MAP } });
		const written = (of: { name: string; repeat?: number }) => of.name.repeat(of.repeat ?? 1);
		for (const of of names.valid) expect(validateViewName(written(of)), written(of)).toBeNull();
		for (const of of names.invalid) expect(validateViewName(written(of)), written(of)).toBeTruthy();
	});

	it("gives the server's reason when it has one for the person", async () => {
		const refused = (status: number, detail = 'Because.') => ({
			error: { detail },
			response: new Response(null, { status })
		});
		api.updateView.mockResolvedValueOnce(refused(400));
		expect(await updateSetup('v', MAP)).toBe('Because.');
		api.updateView.mockResolvedValueOnce(refused(412));
		expect(await updateSetup('v', MAP)).toContain('changed elsewhere');
		api.updateView.mockResolvedValueOnce(refused(500));
		expect(await updateSetup('v', MAP)).toBe("Couldn't update the view. Try again.");
		api.updateView.mockRejectedValueOnce(new Error('offline'));
		expect(await updateSetup('v', MAP)).toBe("Couldn't update the view. Try again.");
	});

	it('tells a view that is not there from one that could not be read', async () => {
		api.getView.mockResolvedValue({ data: view });
		expect(await readView('films')).toBe(view);
		// By its id last, where an update looks for what was read.
		expect(api.getView).toHaveBeenLastCalledWith({ path: { view_id: 'v' } });
		api.getView.mockReset();
		api.getView.mockResolvedValueOnce({ response: new Response(null, { status: 404 }) });
		expect(await readView('films')).toBeNull();
		api.getView.mockRejectedValueOnce(new Error('offline'));
		expect(await readView('films')).toContain('Check that you are online');
	});
});

describe('a saved timeline', () => {
	it('is read as an address and written back the same', () => {
		const params = paramsOf(TIMELINE);
		expect(params.get('date')).toBe('connection/signed_on/');
		expect(params.get('period')).toBe('2020s');
		expect(params.get('order')).toBe('oldest');
		expect(params.get('details')).toBe('to:at,from:signed-by');
		expect(setupOf('timeline', params, nowhere)).toEqual(TIMELINE);
		expect(isChanged(TIMELINE, params, nowhere)).toBe(false);
	});

	it('is changed by its period, its date or its order', () => {
		for (const name of ['period', 'date', 'order', 'details']) {
			const params = paramsOf(TIMELINE);
			params.delete(name);
			expect(isChanged(TIMELINE, params, nowhere)).toBe(true);
		}
	});

	it('leaves out what an address cannot mean', () => {
		const params = new URLSearchParams(
			'period=soon&date=person/born/&order=sideways&details=up:at,to:'
		);
		expect(setupOf('timeline', params, nowhere)).toEqual({
			kind: 'timeline',
			q: null,
			type: null,
			filter: null,
			field: null,
			within: null,
			oldest_first: false,
			connections: null,
			lanes: null
		});
	});
});

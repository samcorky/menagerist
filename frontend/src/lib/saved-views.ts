import { laneBy, laneParams, laneToken } from '$lib/timeline/lanes';
import {
	createView,
	deleteView,
	getView,
	restoreView,
	updateView,
	type ConnectionsViewSetup,
	type MapViewSetup,
	type TimelineViewSetup,
	type ViewResponse
} from '$lib/api/client';
import { errorMessage } from '$lib/api/errors';
import { readSteps } from '$lib/connections-map/words';
import { DISPLAY, type Display } from '$lib/connections-map/display';
import { FILTER_PARAM, filterToken, readFilter } from '$lib/query/items-page';
import { countConditions } from '$lib/query/tree';
import { kindKey, readField, timelineChoices } from '$lib/timeline/words';
import type { Query } from '$lib/query/types';

// Saved views of Explore: a map, connections map or timeline set up and kept by name. A page of Explore
// keeps what it shows in its address, so a saved setup is read as one and written from one.

export type ViewKind = 'map' | 'connections' | 'timeline';
export type ViewSetup = MapViewSetup | ConnectionsViewSetup | TimelineViewSetup;
export type Position = { lat: number; lon: number; zoom: number };

/** What a page knows besides its address: how it is drawn, and where the map is. */
export interface BesidesAddress {
	display: Display;
	position: Position | null;
}

export const EXPLORE_PATHS = {
	map: '/explore/map',
	connections: '/explore/connections',
	timeline: '/explore/timeline'
} as const satisfies Record<ViewKind, string>;

export const VIEW_KIND_LABELS: Record<ViewKind, string> = {
	map: 'Map',
	connections: 'Connections map',
	timeline: 'Timeline'
};
export const viewKindLabel = (kind: string | null | undefined): string =>
	VIEW_KIND_LABELS[kind as ViewKind] ?? 'Saved view';

/** Marks an address that no longer shows the view as it was saved, and so holds all of it. */
export const EDITED_PARAM = 'edited';

export const MAX_VIEW_NAME_LENGTH = 120;
export const viewPath = (slug: string) => `/explore/views/${slug}` as const;

export function validateViewName(name: string): string | null {
	// Characters as the server counts them, where an emoji is one.
	const length = [...name.trim()].length;
	if (length === 0) return 'Give the view a name.';
	return length > MAX_VIEW_NAME_LENGTH
		? `A name can be up to ${MAX_VIEW_NAME_LENGTH} characters.`
		: null;
}

/** The address of a page showing what was saved. */
export function paramsOf(setup: ViewSetup): URLSearchParams {
	const params = new URLSearchParams();
	const put = (name: string, value: string | null | undefined) => {
		if (value) params.set(name, value);
	};
	put('q', setup.q);
	put('type', setup.type);
	// Read back by `readFilter`, which refuses what is not a query.
	const filter = setup.filter as Query | null | undefined;
	if (filter) put(FILTER_PARAM, filterToken({ ...filter, sort: filter.sort ?? [] }));
	if (setup.kind === 'map') {
		if (setup.field) put('field', `${setup.field.key}/${setup.field.sub_key ?? ''}`);
		return params;
	}
	if (setup.kind === 'timeline') {
		const { field } = setup;
		if (field) put('date', `${field.on}/${field.key}/${field.sub_key ?? ''}`);
		put('period', setup.within);
		if (setup.oldest_first) put('order', 'oldest');
		put(
			'details',
			(setup.connections ?? [])
				.map((kind) => kindKey({ ...kind, outgoing: kind.outgoing ?? true }))
				.join(',')
		);
		const by = setup.lanes && laneToken(setup.lanes);
		if (setup.lanes && by) {
			const { layout, order, shown, most, rest, none } = setup.lanes;
			const lanes = laneParams({
				by,
				layout: layout ?? 'columns',
				order: order ?? 'busiest',
				shown: shown ?? [],
				most: most ?? 4,
				rest: rest ?? true,
				none: none ?? true
			});
			for (const [name, value] of Object.entries(lanes)) put(name, value);
		}
		return params;
	}
	put('start', setup.start);
	if (setup.start && setup.steps && setup.steps > 1) put('steps', String(setup.steps));
	put('connection', setup.connection);
	if (setup.as_list) put('view', 'list');
	return params;
}

/** What to save for a page with this address. */
export function setupOf(
	kind: ViewKind,
	params: URLSearchParams,
	besides: BesidesAddress
): ViewSetup {
	const { query } = readFilter(params.get(FILTER_PARAM));
	const shown = {
		q: params.get('q')?.trim() || null,
		type: params.get('type') || null,
		filter:
			countConditions(query) > 0
				? ({ v: query.v, where: query.where, sort: [] } as unknown as Record<string, unknown>)
				: null
	};
	if (kind === 'map') {
		const field = params.get('field');
		const slash = field?.indexOf('/') ?? -1;
		const { position } = besides;
		return {
			kind,
			...shown,
			field:
				field && slash > 0 ? { key: field.slice(0, slash), sub_key: field.slice(slash + 1) } : null,
			position: position && {
				longitude: onTheGlobe(position.lon),
				latitude: position.lat,
				zoom: position.zoom
			}
		};
	}
	if (kind === 'timeline') {
		const { field, within, oldestFirst, details, lanes } = timelineChoices(params);
		const by = lanes && laneBy(lanes.by);
		return {
			kind,
			...shown,
			field: readField(field),
			within,
			oldest_first: oldestFirst,
			connections: details.length ? details : null,
			lanes:
				lanes && by
					? {
							...by,
							layout: lanes.layout,
							order: lanes.order,
							shown: lanes.shown,
							most: lanes.most,
							rest: lanes.rest,
							none: lanes.none
						}
					: null
		};
	}
	const { bySize, ...display } = besides.display;
	const start = params.get('start') || null;
	return {
		kind,
		...shown,
		start,
		steps: start ? readSteps(params.get('steps')) : 1,
		connection: params.get('connection') || null,
		as_list: params.get('view') === 'list',
		display: { ...display, by_size: bySize }
	};
}

/** A map dragged round the world more than once has longitudes past 180. */
function onTheGlobe(longitude: number): number {
	return ((((longitude + 180) % 360) + 360) % 360) - 180;
}

/** How a saved connections map is drawn; the usual way for any choice it does not have. */
export function displayOf(setup: ViewSetup): Display {
	if (setup.kind !== 'connections' || !setup.display) return { ...DISPLAY };
	const { by_size, ...display } = setup.display;
	return { ...DISPLAY, ...display, bySize: by_size ?? DISPLAY.bySize };
}

export function positionOf(setup: ViewSetup): Position | null {
	if (setup.kind !== 'map' || !setup.position) return null;
	const { longitude, latitude, zoom } = setup.position;
	return { lon: longitude, lat: latitude, zoom };
}

/** Whether a map is where it was, give or take what shows on a screen. */
export function samePlace(saved: Position | null, now: Position | null): boolean {
	// One saved without a position shows every place found, wherever that has moved it.
	if (!saved || !now) return true;
	const nearly = (8 * 360) / (256 * 2 ** saved.zoom);
	const apart = Math.abs(onTheGlobe(saved.lon - now.lon));
	return saved.zoom === now.zoom && apart < nearly && Math.abs(saved.lat - now.lat) < nearly;
}

/** As text that is the same whatever order its keys are in, as the server keeps none. */
function inOrder(value: unknown): string {
	return JSON.stringify(value, (_, held: unknown) =>
		held && typeof held === 'object' && !Array.isArray(held)
			? Object.fromEntries(Object.entries(held).sort(([a], [b]) => (a < b ? -1 : 1)))
			: held
	);
}

// How a saved view was drawn when it was left, so that coming back from an item finds it so.
const looks = new Map<string, Display>();
export const keepLook = (id: string, display: Display) => void looks.set(id, display);
export const keptLook = (id: string): Display | null => looks.get(id) ?? null;
export const forgetLook = (id: string) => void looks.delete(id);

/** Whether a page shows something other than what was saved. */
export function isChanged(
	saved: ViewSetup,
	params: URLSearchParams,
	besides: BesidesAddress
): boolean {
	if (!samePlace(positionOf(saved), besides.position)) return true;
	const read = (from: URLSearchParams, display: Display) =>
		inOrder(setupOf(saved.kind, from, { display, position: null }));
	return read(paramsOf(saved), displayOf(saved)) !== read(params, besides.display);
}

/** What an update saves: a view that had no position keeps having none. */
export function updatedSetup(
	saved: ViewSetup,
	params: URLSearchParams,
	besides: BesidesAddress
): ViewSetup {
	const position = positionOf(saved) && (besides.position ?? positionOf(saved));
	return setupOf(saved.kind, params, { ...besides, position });
}

type Answer = { data?: ViewResponse; error?: unknown; response?: Response | null };

/** The view, or in words why not. */
async function told(ask: () => Promise<Answer>, otherwise: string): Promise<ViewResponse | string> {
	let answer: Answer;
	try {
		answer = await ask();
	} catch {
		return otherwise;
	}
	if (answer.data) return answer.data;
	const status = answer.response?.status;
	if (status === 412) {
		return 'This view was changed elsewhere. Reload to see it as it is now.';
	}
	return status === 400 || status === 409 || status === 422
		? errorMessage(answer.error)
		: otherwise;
}

export const saveView = (name: string, setup: ViewSetup) =>
	told(
		() => createView({ body: { name: name.trim(), setup } }),
		"Couldn't save the view. Try again."
	);

export const updateSetup = (id: string, setup: ViewSetup) =>
	told(
		() => updateView({ path: { view_id: id }, body: { setup } }),
		"Couldn't update the view. Try again."
	);

const NOT_CHANGED = "Couldn't change the view. Try again.";

/** Change a view's name, its link or both. */
export const renameView = (id: string, change: { name?: string; slug?: string }) =>
	told(() => updateView({ path: { view_id: id }, body: change }), NOT_CHANGED);

/** Make a view's link from its name again. */
export const regenerateSlug = (id: string) =>
	told(() => updateView({ path: { view_id: id }, body: { regenerate_slug: true } }), NOT_CHANGED);

/** Bring a deleted view back. */
export const bringBack = (id: string) =>
	told(() => restoreView({ path: { view_id: id } }), "Couldn't bring the view back.");

/** Delete a view; resolves with whether it has gone, which one deleted elsewhere has too. */
export async function removeView(id: string): Promise<boolean> {
	try {
		const { error, response } = await deleteView({ path: { view_id: id } });
		return !error || response?.status === 404;
	} catch {
		return false;
	}
}

/** A saved view by its slug or id; null when there is none, and a sentence when it failed. */
export async function readView(slug: string): Promise<ViewResponse | string | null> {
	let missing = false;
	const found = await told(async () => {
		let answer = await getView({ path: { view_id: slug } });
		// Again by its id, which is how it is updated: an update is refused if the view was
		// changed since it was last read at the same address.
		if (answer.data && answer.data.id !== slug) {
			answer = await getView({ path: { view_id: answer.data.id } });
		}
		missing = answer.response?.status === 404;
		return answer;
	}, "Couldn't read this view. Check that you are online, then try again.");
	return missing ? null : found;
}

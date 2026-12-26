import {
	forceCollide,
	forceLink,
	forceManyBody,
	forceSimulation,
	forceX,
	forceY,
	type Simulation,
	type SimulationLinkDatum,
	type SimulationNodeDatum
} from 'd3-force';
import type { ConnectionsMapItemResponse, ConnectionsMapResponse } from '$lib/api/client';
import { DISPLAY, type Display } from './display';

/** An item as a dot, with where the layout has put it. */
export interface Dot extends SimulationNodeDatum {
	id: string;
	item: ConnectionsMapItemResponse;
	radius: number;
	/** How much of it is drawn: 1, or less while another item is picked out. */
	shade: number;
	x: number;
	y: number;
}

/** One connection of a line, and whether it runs the way the line is drawn. */
export interface LineConnection {
	id: string;
	type: string;
	forward: boolean;
}

/** Two items joined, however many connections they have between them. */
export interface Line extends SimulationLinkDatum<Dot> {
	key: string;
	source: Dot;
	target: Dot;
	connections: LineConnection[];
	shade: number;
}

export interface Graph {
	dots: Dot[];
	lines: Line[];
	/** The dots each dot is joined to. */
	neighbours: Map<string, Set<string>>;
	/** How much of it was not there before: 1 for a new map, 0 when only lines changed. */
	fresh: number;
}

export interface Box {
	left: number;
	top: number;
	right: number;
	bottom: number;
}

/** What a view shows: scaled by `k`, then moved by `x` and `y`, as d3-zoom has it. */
export interface View {
	k: number;
	x: number;
	y: number;
}

type Sizes = Pick<Display, 'bySize' | 'size' | 'icons'>;

/**
 * Bigger with more connections, by area, so one with hundreds does not swallow the map; or all
 * the same. An icon needs a little more room.
 */
export function radiusFor(connections: number, { bySize, size, icons }: Sizes = DISPLAY): number {
	const plain = bySize ? Math.min(16, 4 + 1.5 * Math.sqrt(connections)) : 6;
	return (plain + (icons ? 4 : 0)) * size;
}

/**
 * The map without the items joined to nothing else on it, except the one it starts from. The same
 * map when there are none, so that nothing is drawn anew for no reason.
 */
export function joinedOnly<Shown extends Pick<ConnectionsMapResponse, 'items' | 'connections'>>(
	map: Shown
): Shown {
	const joined = new Set(map.connections.flatMap((c) => [c.source_id, c.target_id]));
	const items = map.items.filter((item) => item.steps === 0 || joined.has(item.id));
	return items.length === map.items.length ? map : { ...map, items };
}

/**
 * The dots and lines of an answer. Dots keep the place they had in `before`, so that going a step
 * further or changing a filter does not throw the map about.
 */
export function buildGraph(
	map: Pick<ConnectionsMapResponse, 'items' | 'connections'>,
	before: Graph | null = null
): Graph {
	const placed = new Map((before?.dots ?? []).map((dot) => [dot.id, dot]));
	const dots = map.items.map((item, index): Dot => {
		const old = placed.get(item.id);
		// A spiral, so nothing starts on top of anything else and the layout is the same each time.
		const angle = index * 2.4;
		const distance = 24 * Math.sqrt(index);
		return {
			id: item.id,
			item,
			radius: radiusFor(item.connections),
			shade: old?.shade ?? 1,
			x: old?.x ?? distance * Math.cos(angle),
			y: old?.y ?? distance * Math.sin(angle)
		};
	});
	const byId = new Map(dots.map((dot) => [dot.id, dot]));
	const neighbours = new Map(dots.map((dot) => [dot.id, new Set<string>()]));
	const lines = new Map<string, Line>();
	for (const connection of map.connections) {
		const from = byId.get(connection.source_id);
		const to = byId.get(connection.target_id);
		if (!from || !to) continue;
		const key = [from.id, to.id].sort().join(' ');
		let line = lines.get(key);
		if (!line) {
			line = { key, source: from, target: to, connections: [], shade: 1 };
			lines.set(key, line);
			neighbours.get(from.id)!.add(to.id);
			neighbours.get(to.id)!.add(from.id);
		}
		line.connections.push({
			id: connection.id,
			type: connection.type,
			forward: line.source === from
		});
	}
	const added = dots.filter((dot) => !placed.has(dot.id)).length;
	return {
		dots,
		lines: [...lines.values()],
		neighbours,
		fresh: dots.length === 0 ? 0 : added / dots.length
	};
}

/** Which ends of a line have an arrow: those a connection with a direction runs to. */
export function arrowsOf(
	line: Pick<Line, 'connections'>,
	directional: (type: string) => boolean
): { to: boolean; from: boolean } {
	const directed = line.connections.filter((c) => directional(c.type));
	return { to: directed.some((c) => c.forward), from: directed.some((c) => !c.forward) };
}

/**
 * How hard to shake a new layout: fully for a new map, gently when most of it has its place, and
 * never less than the one before it still had to do.
 */
export function startingHeat(fresh: number, left: number): number {
	return Math.max(0.2 + 0.8 * fresh, Math.min(1, left));
}

/** Fewer steps for a crowd, where each takes longer and the difference shows less. */
export function settlingSteps(dots: number): number {
	return Math.max(100, Math.round(300 - dots * 0.5));
}

/** The forces that pull joined items together and push the rest apart; stopped, to be stepped. */
export function layoutOf(
	graph: Graph,
	heat = 1,
	display: Sizes & Pick<Display, 'spacing'> = DISPLAY
): Simulation<Dot, Line> {
	const { spacing } = display;
	for (const dot of graph.dots) dot.radius = radiusFor(dot.item.connections, display);
	return (
		forceSimulation<Dot, Line>(graph.dots)
			.force(
				'link',
				forceLink<Dot, Line>(graph.lines).distance(
					(line) => 80 * spacing + line.source.radius + line.target.radius
				)
			)
			.force(
				'charge',
				forceManyBody<Dot>()
					.strength(-320 * spacing)
					.distanceMax(700 * spacing)
			)
			// Weak, so that groups with nothing between them stay in sight of each other.
			.force('x', forceX<Dot>(0).strength(0.05))
			.force('y', forceY<Dot>(0).strength(0.05))
			.force(
				'collide',
				forceCollide<Dot>((dot) => dot.radius + 4)
			)
			.alpha(heat)
			.alphaDecay(1 - Math.pow(0.001, 1 / settlingSteps(graph.dots.length)))
			.stop()
	);
}

/** Whether the layout has nothing left to do. */
export function isSettled(layout: Simulation<Dot, Line>): boolean {
	return layout.alpha() < layout.alphaMin();
}

/** Step the layout for up to `ms`, or until it settles. */
export function stepFor(layout: Simulation<Dot, Line>, ms: number, now = performance.now): void {
	const end = now.call(performance) + ms;
	do layout.tick();
	while (!isSettled(layout) && now.call(performance) < end);
}

export function boxOf(dots: Dot[]): Box | null {
	if (dots.length === 0) return null;
	return {
		left: Math.min(...dots.map((d) => d.x - d.radius)),
		top: Math.min(...dots.map((d) => d.y - d.radius)),
		right: Math.max(...dots.map((d) => d.x + d.radius)),
		bottom: Math.max(...dots.map((d) => d.y + d.radius))
	};
}

export const MIN_ZOOM = 0.1;
export const MAX_ZOOM = 4;

/** The view that shows the whole box with some room, without blowing a few dots up. */
export function fitView(box: Box | null, width: number, height: number, room = 48): View {
	if (!box) return { k: 1, x: width / 2, y: height / 2 };
	const k = Math.min(
		(width - 2 * room) / Math.max(1, box.right - box.left),
		(height - 2 * room) / Math.max(1, box.bottom - box.top),
		1.5
	);
	const scale = Math.max(MIN_ZOOM, k);
	return {
		k: scale,
		x: width / 2 - (scale * (box.left + box.right)) / 2,
		y: height / 2 - (scale * (box.top + box.bottom)) / 2
	};
}

/** The view with a dot in the middle, close enough to read what is around it. */
export function viewOf(dot: Dot, view: View, width: number, height: number): View {
	const k = Math.max(view.k, 1);
	return { k, x: width / 2 - dot.x * k, y: height / 2 - dot.y * k };
}

/** The dot under a point of the canvas, with `slack` pixels to spare for a finger. */
export function dotAt(dots: Dot[], view: View, x: number, y: number, slack = 4): Dot | null {
	let best: Dot | null = null;
	let nearest = Infinity;
	for (const dot of dots) {
		const away = Math.hypot(dot.x * view.k + view.x - x, dot.y * view.k + view.y - y);
		if (away <= dot.radius * view.k + slack && away < nearest) {
			best = dot;
			nearest = away;
		}
	}
	return best;
}

/** The dots to name first: `first`, the start, then the ones with the most connections. */
export function byImportance(dots: Dot[], first?: string): Dot[] {
	return [...dots].sort(
		(a, b) =>
			Number(b.id === first) - Number(a.id === first) ||
			Number(b.item.steps === 0) - Number(a.item.steps === 0) ||
			b.item.connections - a.item.connections
	);
}

// How long it takes most of the map to fade, in milliseconds.
const FADE_MS = 70;
// How much is left of what has nothing to do with the item in focus.
export const FADED = 0.15;

export const touches = (line: Line, id: string): boolean =>
	line.source.id === id || line.target.id === id;

/**
 * Bring everything `ms` nearer to how it is drawn with this item in focus, or none; all the way
 * when `ms` is infinite. Says whether there is more to do.
 */
export function shadeFor(graph: Graph, focus: string | null, ms: number): boolean {
	const near = focus === null ? undefined : graph.neighbours.get(focus);
	const share = 1 - Math.exp(-ms / FADE_MS);
	let more = false;
	const bring = (thing: { shade: number }, lit: boolean) => {
		const goal = lit ? 1 : FADED;
		const left = (goal - thing.shade) * (1 - share);
		if (Math.abs(left) < 0.02) thing.shade = goal;
		else {
			thing.shade = goal - left;
			more = true;
		}
	};
	for (const dot of graph.dots) {
		bring(dot, focus === null || dot.id === focus || near?.has(dot.id) === true);
	}
	for (const line of graph.lines) bring(line, focus === null || touches(line, focus));
	return more;
}

/** How clearly names show at a zoom: not at all from afar, and wholly once there is room. */
export function nameStrength(k: number): number {
	return Math.max(0, Math.min(1, (k - 0.5) / 0.4));
}

export function shortName(name: string, most = 28): string {
	const letters = [...name];
	return letters.length <= most
		? name
		: `${letters
				.slice(0, most - 1)
				.join('')
				.trimEnd()}…`;
}

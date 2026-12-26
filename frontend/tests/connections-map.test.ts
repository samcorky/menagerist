import { describe, expect, it } from 'vitest';
import type { ConnectionsMapResponse } from '$lib/api/client';
import { DISPLAY, parseDisplay } from '$lib/connections-map/display';
import { overlaps } from '$lib/connections-map/draw';
import {
	arrowsOf,
	boxOf,
	buildGraph,
	byImportance,
	dotAt,
	fitView,
	FADED,
	isSettled,
	joinedOnly,
	layoutOf,
	MIN_ZOOM,
	nameStrength,
	radiusFor,
	settlingSteps,
	shadeFor,
	shortName,
	startingHeat,
	stepFor,
	touches,
	viewOf
} from '$lib/connections-map/graph';
import { outlineOf } from '$lib/connections-map/icon-path';
import {
	connectionsHere,
	connectionsLine,
	leftOutLine,
	lineName,
	readingsOf,
	readSteps,
	shownLine,
	stepsLabel,
	typeCounts
} from '$lib/connections-map/words';
import { sharedParams } from '$lib/explore';

function mapOf(
	ids: string,
	pairs: [string, string, string?][]
): Pick<ConnectionsMapResponse, 'items' | 'connections'> {
	return {
		items: [...ids].map((id, index) => ({
			id,
			name: id.toUpperCase(),
			type: 'film',
			steps: index === 0 ? 0 : 1,
			connections: pairs.filter(([a, b]) => a === id || b === id).length
		})),
		connections: pairs.map(([source_id, target_id, type = 'by'], index) => ({
			id: `c${index}`,
			source_id,
			target_id,
			type
		}))
	};
}
const oneWay = (type: string) => type !== 'near';

describe('buildGraph', () => {
	it('joins two items with one line, whatever they have between them', () => {
		const map = mapOf('abc', [
			['a', 'b'],
			['b', 'a', 'with'],
			['a', 'c', 'near']
		]);
		const { lines, neighbours } = buildGraph(map);
		expect(lines).toHaveLength(2);
		expect(lines[0].connections.map((c) => [c.type, c.forward])).toEqual([
			['by', true],
			['with', false]
		]);
		expect(arrowsOf(lines[0], oneWay)).toEqual({ to: true, from: true });
		expect(arrowsOf(lines[1], oneWay)).toEqual({ to: false, from: false });
		expect(arrowsOf(lines[0], (type) => type === 'by')).toEqual({ to: true, from: false });
		expect([...neighbours.get('a')!]).toEqual(['b', 'c']);
		expect([...neighbours.get('c')!]).toEqual(['a']);
	});

	it('leaves out a connection to an item it does not have', () => {
		expect(buildGraph(mapOf('a', [['a', 'z']])).lines).toEqual([]);
	});

	it('keeps a dot where it was when more is shown', () => {
		const before = buildGraph(mapOf('ab', [['a', 'b']]));
		before.dots[1].x = 300;
		before.dots[1].y = -40;
		const after = buildGraph(mapOf('acb', [['a', 'b']]), before);
		const b = after.dots.find((dot) => dot.id === 'b')!;
		expect([b.x, b.y]).toEqual([300, -40]);
		expect([before.fresh, after.fresh, buildGraph(mapOf('', [])).fresh]).toEqual([1, 1 / 3, 0]);
	});

	it('starts no two dots in one place', () => {
		const { dots } = buildGraph(mapOf('abcdefgh', []));
		expect(new Set(dots.map((d) => `${d.x.toFixed(2)},${d.y.toFixed(2)}`)).size).toBe(8);
	});
});

describe('the layout', () => {
	it('settles, brings joined items together and gives the same answer each time', () => {
		const run = () => {
			const graph = buildGraph(
				mapOf('abcd', [
					['a', 'b'],
					['c', 'd']
				])
			);
			const layout = layoutOf(graph);
			stepFor(layout, 10_000);
			expect(isSettled(layout)).toBe(true);
			return graph.dots.map((d) => [d.x, d.y]);
		};
		const [a, b, c] = run();
		const away = (p: number[], q: number[]) => Math.hypot(p[0] - q[0], p[1] - q[1]);
		expect(away(a, b)).toBeLessThan(away(a, c));
		expect(run()).toEqual([a, b, c, run()[3]]);
	});

	it('starts gently only when most of it has its place already', () => {
		expect(startingHeat(1, 0)).toBe(1);
		expect(startingHeat(0, 0)).toBeCloseTo(0.2);
		expect(startingHeat(0, 0.9)).toBe(0.9);
	});

	it('takes fewer steps for a crowd', () => {
		expect([0, 100, 500].map(settlingSteps)).toEqual([300, 250, 100]);
	});

	it('stops when its time is up', () => {
		const layout = layoutOf(buildGraph(mapOf('ab', [['a', 'b']])));
		let clock = 0;
		stepFor(layout, 5, () => (clock += 3));
		expect(isSettled(layout)).toBe(false);
	});
});

describe('the view', () => {
	const { dots } = buildGraph(mapOf('ab', []));
	Object.assign(dots[0], { x: 0, y: 0, radius: 10 });
	Object.assign(dots[1], { x: 100, y: 0, radius: 10 });

	it('fits everything, centred, without blowing a few dots up', () => {
		expect(boxOf(dots)).toEqual({ left: -10, top: -10, right: 110, bottom: 10 });
		const view = fitView(boxOf(dots), 600, 400);
		expect(view.k).toBe(1.5);
		expect([50 * view.k + view.x, view.y]).toEqual([300, 200]);
		expect(fitView({ left: 0, top: 0, right: 1e6, bottom: 1 }, 600, 400).k).toBe(MIN_ZOOM);
		expect(boxOf([])).toBeNull();
		expect(fitView(null, 600, 400)).toEqual({ k: 1, x: 300, y: 200 });
	});

	it('finds the nearest dot under a point, with room for a finger', () => {
		const view = { k: 2, x: 5, y: 5 };
		expect(dotAt(dots, view, 5, 5)?.id).toBe('a');
		expect(dotAt(dots, view, 205, 24)?.id).toBe('b');
		expect(dotAt(dots, view, 205, 38)).toBeNull();
		expect(dotAt(dots, view, 205, 38, 14)?.id).toBe('b');
	});

	it('names the start first, then the best connected', () => {
		const graph = buildGraph(
			mapOf('abc', [
				['c', 'b'],
				['c', 'b', 'with']
			])
		);
		graph.dots[2].item.connections = 9;
		expect(byImportance(graph.dots).map((d) => d.id)).toEqual(['a', 'c', 'b']);
	});

	it('knows when two names would overlap', () => {
		const box = { left: 0, top: 0, right: 10, bottom: 10 };
		expect(overlaps(box, { left: 9, top: 9, right: 20, bottom: 20 })).toBe(true);
		expect(overlaps(box, { left: 10, top: 0, right: 20, bottom: 10 })).toBe(false);
	});
});

describe('an item picked out', () => {
	const types = [
		{ slug: 'by', label: 'Directed by', reverse_label: 'Directed', directional: true },
		{ slug: 'near', label: 'Near', directional: false }
	];
	const map = mapOf('abc', [
		['a', 'b'],
		['c', 'a'],
		['b', 'a', 'near']
	]);

	it('reads its connections from its own side', () => {
		const told = readingsOf('a', map, types).map((r) => [r.label, r.items.map((i) => i.name)]);
		expect(told).toEqual([
			['Directed by', ['B']],
			['Directed', ['C']],
			['Near', ['B']]
		]);
		expect(readingsOf('c', mapOf('abc', []), types)).toEqual([]);
	});

	it('names a line from the end asked for', () => {
		const [line, other] = buildGraph(map).lines;
		expect(lineName(line, 'a', types)).toBe('Directed by, Near');
		expect(lineName(line, 'b', types)).toBe('Directed, Near');
		expect([touches(line, 'a'), touches(other, 'b')]).toEqual([true, false]);
	});

	it('is brought to the middle, close enough to read', () => {
		const { dots } = buildGraph(map);
		Object.assign(dots[0], { x: 50, y: -20 });
		expect(viewOf(dots[0], { k: 0.2, x: 0, y: 0 }, 400, 300)).toEqual({ k: 1, x: 150, y: 170 });
		expect(viewOf(dots[0], { k: 2, x: 0, y: 0 }, 400, 300).k).toBe(2);
	});

	it('is named before anything else', () => {
		expect(byImportance(buildGraph(map).dots, 'c')[0].id).toBe('c');
	});

	it('says how many of its connections are not on the map', () => {
		expect(connectionsLine(1, 1)).toBe('1 connection');
		expect(connectionsLine(12, 3)).toBe('12 connections, 3 shown here');
		expect([...connectionsHere(map.connections)]).toEqual([
			['a', 3],
			['b', 2],
			['c', 1]
		]);
	});
});

describe('how it is drawn', () => {
	it('remembers choices, and ignores what makes no sense', () => {
		const chosen = { ...DISPLAY, icons: true, names: 'always', size: 1.5 };
		expect(parseDisplay(JSON.stringify(chosen))).toEqual(chosen);
		for (const stored of [null, 'not json', 'null', '3', '{"size":90,"names":"x","icons":1}']) {
			expect(parseDisplay(stored)).toEqual(DISPLAY);
		}
	});

	it('leaves out items joined to nothing here, but never the start', () => {
		const map = mapOf('abcd', [['b', 'c']]);
		expect(joinedOnly(map).items.map((i) => i.id)).toEqual(['a', 'b', 'c']);
		expect(shownLine(joinedOnly(map), 1)).toBe('3 items · 1 connection · 1 on their own hidden');
		const whole = mapOf('ab', [['a', 'b']]);
		expect(joinedOnly(whole)).toBe(whole);
	});

	it('fades what has nothing to do with the item in focus, over several frames', () => {
		const graph = buildGraph(
			mapOf('abc', [
				['a', 'b'],
				['b', 'c']
			])
		);
		expect(shadeFor(graph, 'a', 16)).toBe(true);
		const [a, b, c] = graph.dots;
		expect([a.shade, b.shade]).toEqual([1, 1]);
		expect(c.shade).toBeLessThan(1);
		expect(c.shade).toBeGreaterThan(FADED);
		expect(shadeFor(graph, 'a', Infinity)).toBe(false);
		expect([c.shade, ...graph.lines.map((l) => l.shade)]).toEqual([FADED, 1, FADED]);
		shadeFor(graph, null, Infinity);
		expect(c.shade).toBe(1);
	});

	it('names dots only from close enough', () => {
		expect([0.3, 0.5, 0.9, 2].map(nameStrength)).toEqual([0, 0, 1, 1]);
		expect(nameStrength(0.7)).toBeCloseTo(0.5);
	});

	it('spreads further with more spacing', () => {
		const width = (spacing: number) => {
			const graph = buildGraph(mapOf('ab', [['a', 'b']]));
			stepFor(layoutOf(graph, 1, { ...DISPLAY, spacing }), Infinity);
			const box = boxOf(graph.dots)!;
			return Math.hypot(box.right - box.left, box.bottom - box.top);
		};
		expect(width(2)).toBeGreaterThan(1.3 * width(1));
	});

	it('writes the parts of an icon as paths', () => {
		const outline = (tag: string, read: Record<string, string>) =>
			outlineOf(tag, (name) => read[name] ?? null);
		expect(outline('path', { d: 'M7 3v18' })).toBe('M7 3v18');
		expect(outline('line', { x1: '1', y1: '2', x2: '3', y2: '4' })).toBe('M1 2L3 4');
		expect(outline('polygon', { points: '1 2 3 4' })).toBe('M1 2 3 4z');
		expect(outline('polyline', { points: '1 2 3 4' })).toBe('M1 2 3 4');
		expect(outline('circle', { cx: '5', cy: '5', r: '2' })).toBe(
			'M3 5a2 2 0 1 0 4 0a2 2 0 1 0 -4 0z'
		);
		expect(outline('ellipse', { cx: '5', cy: '5', rx: '2', ry: '1' })).toContain('a2 1 0');
		expect(outline('rect', { x: '3', y: '3', width: '18', height: '10', rx: '2' })).toBe(
			'M5 3h14a2 2 0 0 1 2 2v6a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-6a2 2 0 0 1 2 -2z'
		);
		expect(outline('title', {})).toBe('');
	});
});

describe('words and sizes', () => {
	it('sizes a dot by its connections, up to a limit', () => {
		expect([0, 4, 5000].map((n) => radiusFor(n))).toEqual([4, 7, 16]);
		const same = { bySize: false, size: 1, icons: false };
		expect([0, 4, 5000].map((n) => radiusFor(n, same))).toEqual([6, 6, 6]);
		expect(radiusFor(4, { bySize: true, size: 2, icons: true })).toBe(22);
	});

	it('shortens a long name without cutting a letter in half', () => {
		expect(shortName('Alien')).toBe('Alien');
		expect(shortName('🎬'.repeat(30), 5)).toBe('🎬🎬🎬🎬…');
	});

	it('keeps the steps of an address within the limits', () => {
		expect(['2', null, '0', '4', '1.5', 'x'].map(readSteps)).toEqual([2, 1, 1, 1, 1, 1]);
		expect([stepsLabel(1), stepsLabel(3)]).toEqual(['1 step away', 'Up to 3 steps away']);
	});

	it('says what is shown and what is not', () => {
		expect(shownLine(mapOf('a', []))).toBe('1 item · 0 connections');
		expect(shownLine(mapOf('ab', [['a', 'b']]))).toBe('2 items · 1 connection');
		expect(leftOutLine(true, true)).toContain('furthest');
		expect(leftOutLine(false, true)).toContain('Narrow it');
		expect(leftOutLine(false, false)).toContain('most connected');
	});

	it('counts the item types, the most common first', () => {
		expect(typeCounts([{ type: null }, { type: 'film' }, { type: 'film' }])).toEqual([
			{ type: 'film', count: 2 },
			{ type: null, count: 1 }
		]);
	});

	it('takes only what every view shares to another one', () => {
		const params = new URLSearchParams('q=alien&type=film&f=abc&start=1&field=x');
		expect(sharedParams(params)).toBe('q=alien&type=film&f=abc');
		expect(sharedParams(new URLSearchParams('start=1'))).toBe('');
	});
});

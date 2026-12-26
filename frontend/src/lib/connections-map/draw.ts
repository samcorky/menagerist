import type { Display } from './display';
import {
	arrowsOf,
	byImportance,
	nameStrength,
	shortName,
	touches,
	type Box,
	type Dot,
	type Graph,
	type Line,
	type View
} from './graph';

/** The colours to draw with, read from the page so they follow its theme. */
export interface Paint {
	line: string;
	text: string;
	halo: string;
	ring: string;
	/** The fill of each type colour. */
	dots: Record<string, string>;
	font: string;
}

const NAME_SIZE = 12;
const NAME_LINE = 16;
// The smallest dot, in pixels on screen, with an icon that can be told from another.
const ICON_LEAST = 7;

/** The item to pick out, and what to call its connections. */
export interface Focus {
	id: string;
	/** The words on a line, read from the item in focus. */
	nameOf: (line: Line) => string;
}

/** How to draw a map, beyond where everything is. */
export interface Style {
	display: Display;
	colourOf: (dot: Dot) => string;
	/** The lines of a dot's icon, on a 24 by 24 square. */
	iconOf: (dot: Dot) => Path2D | undefined;
	directional: (type: string) => boolean;
}

/** Draw the whole map: lines, then dots, then as many names as fit without overlapping. */
export function drawMap(
	context: CanvasRenderingContext2D,
	size: { width: number; height: number; ratio: number },
	graph: Graph,
	view: View,
	paint: Paint,
	style: Style,
	focus: Focus | null = null
): void {
	const { width, height, ratio } = size;
	context.setTransform(ratio, 0, 0, ratio, 0, 0);
	context.clearRect(0, 0, width, height);
	context.save();
	context.translate(view.x, view.y);
	context.scale(view.k, view.k);
	for (const line of graph.lines) {
		context.globalAlpha = line.shade;
		drawLine(context, line, view, paint, style);
	}
	for (const dot of graph.dots) {
		context.globalAlpha = dot.shade;
		drawDot(context, dot, view, paint, style, dot.id === focus?.id);
	}
	context.restore();
	const near = focus && graph.neighbours.get(focus.id);
	const strength = { zoomed: nameStrength(view.k), always: 1, picked: 0 }[style.display.names];
	// The start, and whatever is picked out with its neighbours, are named however far away.
	const strengthOf = (dot: Dot) => {
		if (dot.item.steps === 0) return 1;
		if (focus) return dot.id === focus.id || near?.has(dot.id) ? 1 : 0;
		return strength;
	};
	const taken = drawNames(context, size, graph.dots, view, paint, strengthOf, focus?.id);
	context.globalAlpha = 1;
	if (focus) drawConnections(context, graph, view, paint, focus, taken);
}

function drawLine(
	context: CanvasRenderingContext2D,
	line: Line,
	view: View,
	paint: Paint,
	{ display, directional }: Style
) {
	const { source, target } = line;
	const length = Math.hypot(target.x - source.x, target.y - source.y);
	if (length === 0) return;
	const across = (target.x - source.x) / length;
	const down = (target.y - source.y) / length;
	context.strokeStyle = context.fillStyle = paint.line;
	// A hairline, a little thicker for several connections, and as thin on screen from afar.
	context.lineWidth = Math.min(3, 0.75 + 0.5 * (line.connections.length - 1)) / Math.min(1, view.k);
	context.beginPath();
	context.moveTo(source.x + across * source.radius, source.y + down * source.radius);
	context.lineTo(target.x - across * target.radius, target.y - down * target.radius);
	context.stroke();
	if (!display.arrows) return;
	const arrows = arrowsOf(line, directional);
	if (arrows.to) drawArrow(context, target, across, down);
	if (arrows.from) drawArrow(context, source, -across, -down);
}

function drawArrow(context: CanvasRenderingContext2D, at: Dot, across: number, down: number) {
	const tipX = at.x - across * (at.radius + 1);
	const tipY = at.y - down * (at.radius + 1);
	const backX = tipX - across * 6;
	const backY = tipY - down * 6;
	context.beginPath();
	context.moveTo(tipX, tipY);
	context.lineTo(backX - down * 3, backY + across * 3);
	context.lineTo(backX + down * 3, backY - across * 3);
	context.closePath();
	context.fill();
}

function drawDot(
	context: CanvasRenderingContext2D,
	dot: Dot,
	view: View,
	paint: Paint,
	{ display, colourOf, iconOf }: Style,
	focused: boolean
) {
	context.beginPath();
	context.arc(dot.x, dot.y, dot.radius, 0, 2 * Math.PI);
	context.fillStyle = display.colour
		? (paint.dots[colourOf(dot)] ?? paint.dots.gray)
		: paint.dots.gray;
	context.fill();
	const icon = display.icons && dot.radius * view.k >= ICON_LEAST ? iconOf(dot) : undefined;
	if (icon) {
		const scale = (dot.radius * 1.25) / 24;
		context.save();
		context.translate(dot.x - 12 * scale, dot.y - 12 * scale);
		context.scale(scale, scale);
		context.lineWidth = 2;
		context.lineCap = context.lineJoin = 'round';
		context.strokeStyle = paint.halo;
		context.stroke(icon);
		context.restore();
	}
	if (dot.item.steps !== 0 && !focused) return;
	// A ring for the start, so it is found again after wandering off, and for the one picked.
	context.beginPath();
	context.arc(dot.x, dot.y, dot.radius + 4 / view.k, 0, 2 * Math.PI);
	context.lineWidth = (focused ? 3 : 2) / view.k;
	context.strokeStyle = paint.ring;
	context.stroke();
}

function drawNames(
	context: CanvasRenderingContext2D,
	size: { width: number; height: number },
	dots: Dot[],
	view: View,
	paint: Paint,
	strengthOf: (dot: Dot) => number,
	first: string | undefined
): Box[] {
	context.font = `${NAME_SIZE}px ${paint.font}`;
	context.textAlign = 'center';
	context.textBaseline = 'top';
	context.lineJoin = 'round';
	context.lineWidth = 3;
	context.strokeStyle = paint.halo;
	context.fillStyle = paint.text;
	const taken: Box[] = [];
	for (const dot of byImportance(dots, first)) {
		const strength = strengthOf(dot);
		if (strength === 0) continue;
		const x = dot.x * view.k + view.x;
		const top = (dot.y + dot.radius) * view.k + view.y + 4;
		if (x < 0 || x > size.width || top < 0 || top > size.height) continue;
		const name = shortName(dot.item.name);
		const half = context.measureText(name).width / 2 + 2;
		const box = { left: x - half, right: x + half, top, bottom: top + NAME_LINE };
		if (taken.some((other) => overlaps(box, other))) continue;
		taken.push(box);
		context.globalAlpha = strength;
		context.strokeText(name, x, top);
		context.fillText(name, x, top);
	}
	return taken;
}

/** The words for each connection of the item in focus, halfway along its line, where they fit. */
function drawConnections(
	context: CanvasRenderingContext2D,
	graph: Graph,
	view: View,
	paint: Paint,
	focus: Focus,
	taken: Box[]
) {
	context.font = `italic ${NAME_SIZE - 1}px ${paint.font}`;
	for (const line of graph.lines) {
		if (!touches(line, focus.id)) continue;
		const x = ((line.source.x + line.target.x) / 2) * view.k + view.x;
		const top = ((line.source.y + line.target.y) / 2) * view.k + view.y - NAME_LINE / 2;
		const words = shortName(focus.nameOf(line));
		const half = context.measureText(words).width / 2 + 2;
		const box = { left: x - half, right: x + half, top, bottom: top + NAME_LINE };
		if (taken.some((other) => overlaps(box, other))) continue;
		taken.push(box);
		context.strokeText(words, x, top);
		context.fillText(words, x, top);
	}
}

export function overlaps(a: Box, b: Box): boolean {
	return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

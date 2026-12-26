import {
	arrowsOf,
	byImportance,
	shortName,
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

/** Draw the whole map: lines, then dots, then as many names as fit without overlapping. */
export function drawMap(
	context: CanvasRenderingContext2D,
	size: { width: number; height: number; ratio: number },
	graph: Graph,
	view: View,
	paint: Paint,
	colourOf: (dot: Dot) => string,
	directional: (type: string) => boolean
): void {
	const { width, height, ratio } = size;
	context.setTransform(ratio, 0, 0, ratio, 0, 0);
	context.clearRect(0, 0, width, height);
	context.save();
	context.translate(view.x, view.y);
	context.scale(view.k, view.k);
	for (const line of graph.lines) drawLine(context, line, view, paint, directional);
	for (const dot of graph.dots) drawDot(context, dot, view, paint, colourOf(dot));
	context.restore();
	drawNames(context, size, graph, view, paint);
}

function drawLine(
	context: CanvasRenderingContext2D,
	line: Line,
	view: View,
	paint: Paint,
	directional: (type: string) => boolean
) {
	const { source, target } = line;
	const length = Math.hypot(target.x - source.x, target.y - source.y);
	if (length === 0) return;
	const across = (target.x - source.x) / length;
	const down = (target.y - source.y) / length;
	context.strokeStyle = context.fillStyle = paint.line;
	// Thicker for several connections, and never thinner than a pixel on screen.
	context.lineWidth = Math.min(4, 1 + 0.75 * (line.connections.length - 1)) / Math.min(1, view.k);
	context.beginPath();
	context.moveTo(source.x + across * source.radius, source.y + down * source.radius);
	context.lineTo(target.x - across * target.radius, target.y - down * target.radius);
	context.stroke();
	const arrows = arrowsOf(line, directional);
	if (arrows.to) drawArrow(context, target, across, down);
	if (arrows.from) drawArrow(context, source, -across, -down);
}

function drawArrow(context: CanvasRenderingContext2D, at: Dot, across: number, down: number) {
	const tipX = at.x - across * (at.radius + 1);
	const tipY = at.y - down * (at.radius + 1);
	const backX = tipX - across * 8;
	const backY = tipY - down * 8;
	context.beginPath();
	context.moveTo(tipX, tipY);
	context.lineTo(backX - down * 4, backY + across * 4);
	context.lineTo(backX + down * 4, backY - across * 4);
	context.closePath();
	context.fill();
}

function drawDot(
	context: CanvasRenderingContext2D,
	dot: Dot,
	view: View,
	paint: Paint,
	colour: string
) {
	context.beginPath();
	context.arc(dot.x, dot.y, dot.radius, 0, 2 * Math.PI);
	context.fillStyle = colour;
	context.fill();
	if (dot.item.steps !== 0) return;
	// The start has a ring, so it is found again after wandering off.
	context.beginPath();
	context.arc(dot.x, dot.y, dot.radius + 4 / view.k, 0, 2 * Math.PI);
	context.lineWidth = 2 / view.k;
	context.strokeStyle = paint.ring;
	context.stroke();
}

function drawNames(
	context: CanvasRenderingContext2D,
	size: { width: number; height: number },
	graph: Graph,
	view: View,
	paint: Paint
) {
	context.font = `${NAME_SIZE}px ${paint.font}`;
	context.textAlign = 'center';
	context.textBaseline = 'top';
	context.lineJoin = 'round';
	context.lineWidth = 3;
	context.strokeStyle = paint.halo;
	context.fillStyle = paint.text;
	const taken: Box[] = [];
	for (const dot of byImportance(graph.dots)) {
		const x = dot.x * view.k + view.x;
		const top = (dot.y + dot.radius) * view.k + view.y + 4;
		if (x < 0 || x > size.width || top < 0 || top > size.height) continue;
		const name = shortName(dot.item.name);
		const half = context.measureText(name).width / 2 + 2;
		const box = { left: x - half, right: x + half, top, bottom: top + NAME_LINE };
		if (taken.some((other) => overlaps(box, other))) continue;
		taken.push(box);
		context.strokeText(name, x, top);
		context.fillText(name, x, top);
	}
}

export function overlaps(a: Box, b: Box): boolean {
	return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

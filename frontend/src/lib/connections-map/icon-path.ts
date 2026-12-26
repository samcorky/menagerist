/** The outline of one part of an icon's SVG, written as the `d` of a path so a canvas can draw it. */
export function outlineOf(tag: string, read: (attribute: string) => string | null): string {
	const at = (attribute: string) => Number(read(attribute) ?? 0);
	const oval = (x: number, y: number, across: number, down: number) =>
		`M${x - across} ${y}a${across} ${down} 0 1 0 ${2 * across} 0a${across} ${down} 0 1 0 ${-2 * across} 0z`;
	switch (tag) {
		case 'path':
			return read('d') ?? '';
		case 'circle':
			return oval(at('cx'), at('cy'), at('r'), at('r'));
		case 'ellipse':
			return oval(at('cx'), at('cy'), at('rx'), at('ry'));
		case 'line':
			return `M${at('x1')} ${at('y1')}L${at('x2')} ${at('y2')}`;
		case 'polyline':
			return `M${read('points') ?? ''}`;
		case 'polygon':
			return `M${read('points') ?? ''}z`;
		case 'rect': {
			const [x, y, width, height] = [at('x'), at('y'), at('width'), at('height')];
			const round = Math.min(Number(read('rx') ?? read('ry') ?? 0), width / 2, height / 2);
			const corner = (across: number, down: number) => `a${round} ${round} 0 0 1 ${across} ${down}`;
			return [
				`M${x + round} ${y}h${width - 2 * round}`,
				`${corner(round, round)}v${height - 2 * round}`,
				`${corner(-round, round)}h${2 * round - width}`,
				`${corner(-round, -round)}v${2 * round - height}`,
				`${corner(round, -round)}z`
			].join('');
		}
		default:
			return '';
	}
}

/** Everything an icon draws. */
export function iconPath(svg: SVGElement): Path2D {
	const path = new Path2D();
	for (const part of svg.children) {
		const outline = outlineOf(part.tagName.toLowerCase(), (name) => part.getAttribute(name));
		if (outline) path.addPath(new Path2D(outline));
	}
	return path;
}

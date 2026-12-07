// The rules of the media viewer (#1208), kept apart from the component so they can be tested:
// which key does what, how the picture shown changes, and how zoom, pan and swipe behave.

export type ViewerAction =
	| 'previous'
	| 'next'
	| 'zoomIn'
	| 'zoomOut'
	| 'fit'
	| 'fullscreen'
	| 'details'
	| 'cover'
	| 'download'
	| 'delete';

const KEYS: Record<string, ViewerAction> = {
	ArrowLeft: 'previous',
	ArrowRight: 'next',
	'+': 'zoomIn',
	'=': 'zoomIn',
	'-': 'zoomOut',
	'0': 'fit',
	f: 'fullscreen',
	i: 'details',
	c: 'cover',
	d: 'download',
	Delete: 'delete'
};

/** What a key does in the viewer, or null. Escape is left to the dialog, and a key held with Ctrl, Cmd or Alt to the browser. */
export function keyAction(event: {
	key: string;
	ctrlKey?: boolean;
	metaKey?: boolean;
	altKey?: boolean;
}): ViewerAction | null {
	if (event.ctrlKey || event.metaKey || event.altKey) return null;
	return KEYS[event.key] ?? KEYS[event.key.toLowerCase()] ?? null;
}

/** The picture one step on, stopping at either end. */
export function step(index: number, count: number, by: 1 | -1): number {
	return Math.min(Math.max(index + by, 0), Math.max(count - 1, 0));
}

/** "3 of 8" for the picture at `index`. */
export function positionLabel(index: number, count: number): string {
	return `${index + 1} of ${count}`;
}

/** Which picture to show after the one at `index` is removed from `count`, or null if none is left. */
export function afterRemoval(index: number, count: number): number | null {
	if (count <= 1) return null;
	return Math.min(index, count - 2);
}

export const ZOOM_STEPS = [1, 1.5, 2, 3, 5] as const;
const MAX_ZOOM = ZOOM_STEPS[ZOOM_STEPS.length - 1];

export function zoomIn(zoom: number): number {
	return ZOOM_STEPS.find((level) => level > zoom) ?? MAX_ZOOM;
}

export function zoomOut(zoom: number): number {
	return [...ZOOM_STEPS].reverse().find((level) => level < zoom) ?? 1;
}

/** The zoom for a pinch that started at `startZoom` with the fingers `startDistance` apart. */
export function pinchZoom(startZoom: number, startDistance: number, distance: number): number {
	if (startDistance <= 0) return startZoom;
	return Math.min(Math.max((startZoom * distance) / startDistance, 1), MAX_ZOOM);
}

export type Point = { x: number; y: number };

/** Keep a zoomed picture's edges from leaving the frame; one that fits does not move. */
export function clampPan(pan: Point, zoom: number, box: { w: number; h: number }): Point {
	const limitX = (box.w * (zoom - 1)) / 2;
	const limitY = (box.h * (zoom - 1)) / 2;
	return {
		x: Math.min(Math.max(pan.x, -limitX), limitX) || 0,
		y: Math.min(Math.max(pan.y, -limitY), limitY) || 0
	};
}

/** A clear sideways swipe at fit moves to the next or previous picture; anything else does not. */
export function swipeAction(dx: number, dy: number, zoom: number, threshold = 60) {
	if (zoom > 1 || Math.abs(dx) < threshold || Math.abs(dy) > Math.abs(dx)) return null;
	return dx < 0 ? 'next' : 'previous';
}

import { describe, expect, it } from 'vitest';
import {
	afterRemoval,
	clampPan,
	keyAction,
	pinchZoom,
	positionLabel,
	step,
	swipeAction,
	zoomIn,
	zoomOut
} from '$lib/media-viewer';

describe('keyAction', () => {
	it('maps the viewer keys to what they do', () => {
		expect(keyAction({ key: 'ArrowLeft' })).toBe('previous');
		expect(keyAction({ key: 'ArrowRight' })).toBe('next');
		expect(keyAction({ key: '+' })).toBe('zoomIn');
		expect(keyAction({ key: '=' })).toBe('zoomIn');
		expect(keyAction({ key: '-' })).toBe('zoomOut');
		expect(keyAction({ key: '0' })).toBe('fit');
		expect(keyAction({ key: 'f' })).toBe('fullscreen');
		expect(keyAction({ key: 'I' })).toBe('details');
		expect(keyAction({ key: 'c' })).toBe('cover');
		expect(keyAction({ key: 'd' })).toBe('download');
		expect(keyAction({ key: 'Delete' })).toBe('delete');
	});

	it('leaves Escape to the dialog and ignores other keys', () => {
		expect(keyAction({ key: 'Escape' })).toBeNull();
		expect(keyAction({ key: 'q' })).toBeNull();
	});

	it('ignores a key held with Ctrl, Cmd or Alt, so browser shortcuts still work', () => {
		expect(keyAction({ key: 'd', ctrlKey: true })).toBeNull();
		expect(keyAction({ key: '-', metaKey: true })).toBeNull();
		expect(keyAction({ key: 'f', altKey: true })).toBeNull();
	});
});

describe('step and positionLabel', () => {
	it('moves one at a time and stops at either end', () => {
		expect(step(2, 8, 1)).toBe(3);
		expect(step(2, 8, -1)).toBe(1);
		expect(step(0, 8, -1)).toBe(0);
		expect(step(7, 8, 1)).toBe(7);
	});

	it('says where the person is, counting from one', () => {
		expect(positionLabel(2, 8)).toBe('3 of 8');
		expect(positionLabel(0, 1)).toBe('1 of 1');
	});
});

describe('afterRemoval', () => {
	it('shows the next picture, or the new last one, and none when nothing is left', () => {
		expect(afterRemoval(2, 8)).toBe(2);
		expect(afterRemoval(7, 8)).toBe(6);
		expect(afterRemoval(0, 1)).toBeNull();
	});
});

describe('zoom', () => {
	it('steps through the zoom levels and stops at the ends', () => {
		expect(zoomIn(1)).toBe(1.5);
		expect(zoomIn(1.5)).toBe(2);
		expect(zoomIn(5)).toBe(5);
		expect(zoomOut(2)).toBe(1.5);
		expect(zoomOut(1)).toBe(1);
	});

	it('follows a pinch, kept between fit and the largest zoom', () => {
		expect(pinchZoom(1, 100, 200)).toBe(2);
		expect(pinchZoom(2, 100, 10)).toBe(1);
		expect(pinchZoom(4, 100, 400)).toBe(5);
	});
});

describe('clampPan', () => {
	const box = { w: 400, h: 300 };

	it('does not move a picture that fits', () => {
		expect(clampPan({ x: 50, y: -20 }, 1, box)).toEqual({ x: 0, y: 0 });
	});

	it('keeps the edges of a zoomed picture from leaving the frame', () => {
		expect(clampPan({ x: 500, y: -500 }, 2, box)).toEqual({ x: 200, y: -150 });
		expect(clampPan({ x: 30, y: 40 }, 2, box)).toEqual({ x: 30, y: 40 });
	});
});

describe('swipeAction', () => {
	it('is next or previous for a clear sideways swipe at fit', () => {
		expect(swipeAction(-90, 10, 1)).toBe('next');
		expect(swipeAction(90, -10, 1)).toBe('previous');
	});

	it('ignores a short, mostly vertical or zoomed-in drag', () => {
		expect(swipeAction(-30, 0, 1)).toBeNull();
		expect(swipeAction(-90, 120, 1)).toBeNull();
		expect(swipeAction(-90, 0, 2)).toBeNull();
	});
});

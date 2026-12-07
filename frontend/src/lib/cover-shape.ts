// The shape (width over height) of a cover as the person has already seen it, so the page that
// opens it can hold the same space while it loads instead of guessing one and jumping when the
// picture arrives. Kept in memory only; the most recent few hundred are remembered.

const MOST = 400;
const shapes = new Map<string, number>();

/** Remember the shape of the picture shown for an item. A picture with no size is ignored. */
export function rememberShape(id: string, width: number, height: number): void {
	if (!(width > 0 && height > 0)) return;
	shapes.delete(id);
	shapes.set(id, width / height);
	if (shapes.size > MOST) {
		const oldest = shapes.keys().next().value;
		if (oldest !== undefined) shapes.delete(oldest);
	}
}

/** The shape last seen for an item's picture, or null when it has not been seen. */
export function shapeOf(id: string): number | null {
	return shapes.get(id) ?? null;
}

/** Inline style that holds a picture's shape, or nothing when it is not known. */
export function holdShape(id: string): string | undefined {
	const shape = shapeOf(id);
	return shape === null ? undefined : `aspect-ratio: ${shape.toFixed(4)}`;
}

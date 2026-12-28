import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

// Whether something shows the hand or the arrow is one rule in `routes/layout.css` (#1788): the
// hand on everything that can be pressed, the arrow on what is disabled. A component setting its
// own would make one card, button or menu row behave unlike the rest. Cursors that say something
// else (grab for dragging, help, text) are not this rule's and stay where they are.
const SRC = join(__dirname, '..', 'src');
const OWN = /(?<![\w-])(?:[\w[\]=-]+:)*cursor-(?:pointer|default|not-allowed)(?![\w-])/;

// Each with the reason it may set the cursor itself.
const ALLOWED: Record<string, string> = {
	'lib/connections-map/connections-canvas.svelte':
		'a drawn map: the hand only over a node, grab on the rest'
};

function sources(dir: string): string[] {
	return readdirSync(dir).flatMap((name) => {
		const path = join(dir, name);
		if (name === 'generated') return [];
		if (statSync(path).isDirectory()) return sources(path);
		return /\.(ts|svelte)$/.test(name) ? [path] : [];
	});
}

describe('cursors', () => {
	it('come from the one rule, not from components', () => {
		const offenders = sources(SRC)
			.map((path) => relative(SRC, path).replaceAll('\\', '/'))
			.filter((path) => !(path in ALLOWED))
			.filter((path) => OWN.test(readFileSync(join(SRC, path), 'utf-8')));
		expect(offenders).toEqual([]);
	});

	it('are set by the stylesheet for what can and cannot be pressed', () => {
		const css = readFileSync(join(SRC, 'routes', 'layout.css'), 'utf-8');
		expect(css).toMatch(/\[role='menuitem'\][\s\S]*cursor: pointer/);
		expect(css).toMatch(/\[aria-disabled='true'\][\s\S]*cursor: default/);
	});

	it('allows only files that still exist', () => {
		const known = new Set(sources(SRC).map((p) => relative(SRC, p).replaceAll('\\', '/')));
		expect(Object.keys(ALLOWED).filter((path) => !known.has(path))).toEqual([]);
	});
});

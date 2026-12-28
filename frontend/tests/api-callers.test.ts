import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// Every API route is called by the app, or says who does call it (#1795). A route that neither the
// app nor anyone else calls is a dead end: kept by habit, documented, tested and secured for no one.
// A route the app reaches only by an address (a picture, a download) or that serves an outside
// caller (a probe, Prometheus, API clients) says so on the route itself, as `x-caller`.
const ROOT = join(__dirname, '..');
const SRC = join(ROOT, 'src');
const SDK = join(SRC, 'lib', 'api', 'generated', 'sdk.gen.ts');
const SCHEMA = join(ROOT, '..', 'openapi.json');
const METHODS = ['get', 'post', 'put', 'patch', 'delete'] as const;

// Routes whose caller is still to be built, each with where that happens. Empty once #1795 is done.
const PENDING: Record<string, string> = {
	restoreEdgeType: 'Undo after deleting a connection type (#1795)',
	importUserData: 'personal import, or the route goes (#1795)',
	pruneBackups: 'applying backup retention, or the route goes (#1795)'
};

type Operation = { operationId?: string; 'x-caller'?: string };
type Schema = { paths: Record<string, Partial<Record<(typeof METHODS)[number], Operation>>> };

function sources(dir: string): string[] {
	return readdirSync(dir).flatMap((name) => {
		const path = join(dir, name);
		if (name === 'generated') return [];
		if (statSync(path).isDirectory()) return sources(path);
		return /\.(ts|svelte)$/.test(name) ? [path] : [];
	});
}

/** The generated client's function for each route, by method and path. */
function clientFunctions(): Map<string, string> {
	const sdk = readFileSync(SDK, 'utf-8');
	const found = new Map<string, string>();
	const pattern = /export const (\w+) = [\s\S]*?\)\.(\w+)<[\s\S]*?url: '([^']+)'/g;
	for (const [, name, method, url] of sdk.matchAll(pattern)) found.set(`${method} ${url}`, name);
	return found;
}

const schema = JSON.parse(readFileSync(SCHEMA, 'utf-8')) as Schema;
const functions = clientFunctions();
const code = sources(SRC).map((path) => readFileSync(path, 'utf-8'));
const routes = Object.entries(schema.paths).flatMap(([path, operations]) =>
	METHODS.flatMap((method) => {
		const operation = operations[method];
		if (!operation) return [];
		const name = functions.get(`${method} ${path}`) ?? '';
		return [{ route: `${method.toUpperCase()} ${path}`, name, caller: operation['x-caller'] }];
	})
);
const called = (name: string) =>
	name !== '' && code.some((text) => new RegExp(`\\b${name}\\b`).test(text));

describe('API routes', () => {
	it('each have a function in the generated client', () => {
		expect(routes.filter(({ name }) => name === '').map(({ route }) => route)).toEqual([]);
	});

	it('are each called by the app or say who calls them', () => {
		const dead = routes
			.filter(({ name, caller }) => !caller && !(name in PENDING) && !called(name))
			.map(({ route, name }) => `${route} (${name})`);
		expect(dead).toEqual([]);
	});

	it('say who calls them only when the app does not', () => {
		const both = routes
			.filter(({ name, caller }) => caller && called(name))
			.map(({ route }) => route);
		expect(both).toEqual([]);
	});

	it('wait for a caller only while it is still to be built', () => {
		const built = Object.keys(PENDING).filter(
			(name) => called(name) || !routes.some((route) => route.name === name)
		);
		expect(built).toEqual([]);
	});
});

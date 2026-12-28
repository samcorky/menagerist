import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// Every API route is called by the app through the generated client, or is pinned below with who
// does call it (#1795). A route nobody calls is a dead end: kept by habit, documented, tested and
// secured for no one. Removing a route removes its pin, and calling a pinned one from the app
// means its pin goes too, so the list stays true.
const ROOT = join(__dirname, '..');
const SRC = join(ROOT, 'src');
const SDK = join(SRC, 'lib', 'api', 'generated', 'sdk.gen.ts');
const SCHEMA = join(ROOT, '..', 'openapi.json');
const METHODS = ['get', 'post', 'put', 'patch', 'delete'] as const;

// Routes the app does not call through the client, by client function, with who does.
const NOT_CALLED_BY_THE_APP: Record<string, string> = {
	getHealth: 'container and load-balancer health probes',
	getMetrics: 'Prometheus',
	getWebAppManifest: 'the browser, installing the app',
	streamMediaContent: 'the app, through `content_url` on a file',
	streamMediaThumbnail: 'the app, through `thumbnail_url` on a file',
	getCandidateImage: "the app, through `image_url` on a source's record",
	getUserAvatar: 'the app, through the avatar address it builds',
	downloadBackup: 'the app, by link on the Backups page',
	downloadUserExport: 'the app, by link on a personal export',
	getNodeType: 'API clients reading one item type',
	getEdgeType: 'API clients reading one connection type',
	getSavedMapping: 'API clients reading one saved mapping',
	getMedia: 'API clients reading one file, even a staged one that no list holds',
	detachMedia:
		'API clients taking a file off one of several things; the app attaches each file once, so deletes'
};

// Routes whose caller in the app is still to be built, with where. Empty once #1795 is done.
const PENDING: Record<string, string> = {
	restoreEdgeType: 'Undo after deleting a connection type (#1795)',
	importUserData: 'personal import, or the route goes (#1795)',
	pruneBackups: 'applying backup retention, or the route goes (#1795)'
};

type Schema = { paths: Record<string, Partial<Record<(typeof METHODS)[number], object>>> };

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
	METHODS.flatMap((method) =>
		operations[method]
			? [
					{
						route: `${method.toUpperCase()} ${path}`,
						name: functions.get(`${method} ${path}`) ?? ''
					}
				]
			: []
	)
);
const names = new Set(routes.map(({ name }) => name));
const called = (name: string) => code.some((text) => new RegExp(`\\b${name}\\b`).test(text));

describe('API routes', () => {
	it('each have a function in the generated client', () => {
		expect(routes.filter(({ name }) => name === '').map(({ route }) => route)).toEqual([]);
	});

	it('are each called by the app or pinned with who calls them', () => {
		const dead = routes
			.filter(({ name }) => name !== '' && !(name in NOT_CALLED_BY_THE_APP) && !(name in PENDING))
			.filter(({ name }) => !called(name))
			.map(({ route, name }) => `${route} (${name})`);
		expect(dead).toEqual([]);
	});

	it('are pinned only while they exist and the app does not call them', () => {
		const stale = [...Object.keys(NOT_CALLED_BY_THE_APP), ...Object.keys(PENDING)].filter(
			(name) => !names.has(name) || called(name)
		);
		expect(stale).toEqual([]);
	});
});

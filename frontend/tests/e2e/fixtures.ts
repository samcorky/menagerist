import { readFileSync, statSync } from 'node:fs';
import {
	test as base,
	request as playwrightRequest,
	type APIRequestContext,
	type Browser,
	type BrowserContext,
	type Page
} from '@playwright/test';

import { serverLogPath } from './server-logs';

export * from '@playwright/test';

/** The most of a log a failed test attaches, from its end. */
const MAX_LOG_BYTES = 200_000;

function logSize(file: string): number {
	try {
		return statSync(file).size;
	} catch {
		return 0;
	}
}

/** What `file` gained since `from`, or nothing when it is missing. */
function logSince(file: string, from: number): string {
	try {
		const text = readFileSync(file).subarray(from);
		return text.subarray(Math.max(0, text.length - MAX_LOG_BYTES)).toString('utf-8');
	} catch {
		return '';
	}
}

/** Backend port of worker 0; worker i listens on this + i (see playwright.config.ts). */
export const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT ?? 8100);

/** Backend port of the `auth` project (its own empty database, see auth.spec.ts). */
export const AUTH_BACKEND_PORT = Number(process.env.E2E_AUTH_BACKEND_PORT ?? 8190);

/** The `cookies` projects' backend (plain HTTP) and the TLS proxy in front of it (see tls-proxy.mjs). */
export const COOKIES_BACKEND_PORT = Number(process.env.E2E_COOKIES_BACKEND_PORT ?? 8191);
export const COOKIES_TLS_PORT = Number(process.env.E2E_COOKIES_TLS_PORT ?? 8192);
// A second TLS proxy that removes the browser's Origin and Sec-Fetch-* headers.
export const COOKIES_STRIPPING_PORT = Number(process.env.E2E_COOKIES_STRIPPING_PORT ?? 8193);

export type Credentials = { username: string; displayName: string; password: string };

/** The administrator every worker database is set up with (the password is the stable constant). */
export const E2E_ADMIN: Credentials = {
	username: 'e2e-admin',
	displayName: 'E2E Admin',
	password: 'e2e-admin-password-1'
};

// One light grey pixel, which a map stretches to a tile.
const BLANK_TILE = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGN49+4dAAWqAtSUnzybAAAAAElFTkSuQmCC',
	'base64'
);

// The device cookie's name, with or without the `__Host-Http-` prefix.
const DEVICE = 'menagerist-device';

type StorageState = Awaited<ReturnType<APIRequestContext['storageState']>>;
export type Session = { storageState: StorageState };

/** The context options that make a browser context act as a signed-in user. */
export function sessionOptions(baseURL: string, session: Session) {
	return { baseURL, storageState: session.storageState };
}

/**
 * The same for an API context. It sends the app's own `Origin`, as a browser would: the server
 * refuses cookie-authenticated unsafe requests without it. Browser contexts must not set it.
 */
export function apiSessionOptions(baseURL: string, session: Session) {
	return { ...sessionOptions(baseURL, session), extraHTTPHeaders: { Origin: baseURL } };
}

/**
 * A session is copied into many contexts, each of them a separate browser, so it leaves out the
 * device cookie that remembers the one browser it was made in. Sharing it would make a later
 * sign-in in any of them end this session, as signing in again in the same browser does.
 */
async function captureSession(api: APIRequestContext): Promise<Session> {
	const state = await api.storageState();
	return {
		storageState: { ...state, cookies: state.cookies.filter((c) => !c.name.endsWith(DEVICE)) }
	};
}

/** Signs in through the API and returns the session; throws on bad credentials. */
export async function signInViaApi(
	baseURL: string,
	username: string,
	password: string
): Promise<Session> {
	const api = await playwrightRequest.newContext({ baseURL });
	try {
		const res = await api.post('/api/v1/auth/login', { data: { username, password } });
		if (!res.ok()) throw new Error(`Sign-in as ${username} failed with ${res.status()}.`);
		return await captureSession(api);
	} finally {
		await api.dispose();
	}
}

/** Changes the password of the account `session` belongs to and returns its new session. */
export async function changePasswordViaApi(
	baseURL: string,
	session: Session,
	current: string,
	next: string
): Promise<Session> {
	const api = await playwrightRequest.newContext({
		...apiSessionOptions(baseURL, session)
	});
	try {
		const res = await api.post('/api/v1/me/password', {
			data: { current_password: current, new_password: next }
		});
		if (!res.ok()) throw new Error(`Password change failed with ${res.status()}.`);
		return await captureSession(api);
	} finally {
		await api.dispose();
	}
}

/**
 * Makes sure the backend at `baseURL` has the e2e administrator and returns their session. A
 * fresh database goes through the real first-run setup; one that already has users signs in.
 */
export async function ensureAdminSession(baseURL: string): Promise<Session> {
	const api = await playwrightRequest.newContext({ baseURL });
	try {
		const status = await api.get('/api/v1/auth/status');
		const { setup_required } = (await status.json()) as { setup_required: boolean };
		const res = setup_required
			? await api.post('/api/v1/auth/setup', {
					data: {
						username: E2E_ADMIN.username,
						display_name: E2E_ADMIN.displayName,
						password: E2E_ADMIN.password
					}
				})
			: await api.post('/api/v1/auth/login', {
					data: { username: E2E_ADMIN.username, password: E2E_ADMIN.password }
				});
		if (!res.ok()) {
			throw new Error(
				`Could not ${setup_required ? 'set up' : 'sign in to'} the e2e database at ${baseURL} ` +
					`(${res.status()}). If it was created by an older run with a different admin ` +
					`password, drop the e2e volume with "uv run poe e2e-db-down" and migrate again.`
			);
		}
		return await captureSession(api);
	} finally {
		await api.dispose();
	}
}

/**
 * Each worker has its own backend (serving the built SPA) and database, so `baseURL` follows
 * `parallelIndex`. The worker signs in once as the e2e admin (setting the database up on its
 * first run); `page` and `request` then both carry that session; `request` also sends the app's `Origin`.
 */
export const test = base.extend<
	{ attachServerLogs: void },
	{ workerBaseURL: string; workerSession: Session }
>({
	// A failed test attaches what its backend and worker logged while it ran, so a 500 comes with
	// its traceback. The files are written by tee-log.mjs (see playwright.config.ts).
	attachServerLogs: [
		// eslint-disable-next-line no-empty-pattern -- Playwright parses the first argument
		async ({}, use, testInfo) => {
			const files = (['backend', 'worker'] as const).map((role) => ({
				role,
				file: serverLogPath(`w${testInfo.parallelIndex}`, role)
			}));
			const starts = files.map(({ file }) => logSize(file));
			await use();
			if (testInfo.status === testInfo.expectedStatus) return;
			for (const [i, { role, file }] of files.entries()) {
				const body = logSince(file, starts[i]);
				if (body) await testInfo.attach(`${role}-log`, { body, contentType: 'text/plain' });
			}
		},
		{ auto: true }
	],
	workerBaseURL: [
		// eslint-disable-next-line no-empty-pattern -- Playwright parses the first argument
		async ({}, use, workerInfo) => {
			await use(`http://localhost:${BACKEND_PORT + workerInfo.parallelIndex}`);
		},
		{ scope: 'worker' }
	],
	workerSession: [
		async ({ workerBaseURL }, use) => {
			await use(await ensureAdminSession(workerBaseURL));
		},
		{ scope: 'worker' }
	],
	baseURL: async ({ workerBaseURL }, use) => {
		await use(workerBaseURL);
	},
	storageState: async ({ workerSession }, use) => {
		await use(workerSession.storageState);
	},
	// A route handler still awaiting `route.fetch()` when a test ends (a search fired by its last
	// keystroke) would otherwise throw "Test ended" and be reported against the next test.
	page: async ({ page }, use) => {
		// Maps are on by default: answer for the tile server, so no test calls it.
		await page.route('https://tile.openstreetmap.org/**', (route) =>
			route.fulfill({ contentType: 'image/png', body: BLANK_TILE })
		);
		await use(page);
		await page.unrouteAll({ behavior: 'ignoreErrors' });
	},
	request: async ({ playwright, workerBaseURL, workerSession }, use) => {
		const api = await playwright.request.newContext(
			apiSessionOptions(workerBaseURL, workerSession)
		);
		await use(api);
		await api.dispose();
	}
});

export type SignedInUser = { page: Page; context: BrowserContext; request: APIRequestContext };

/** Open a signed-in browser context for a non-admin session. */
export async function openSession(
	browser: Browser,
	baseURL: string,
	session: Session
): Promise<SignedInUser> {
	const context = await browser.newContext(sessionOptions(baseURL, session));
	const page = await context.newPage();
	// A browser context's own `request` cannot send `Origin`, which the server requires.
	const request = await playwrightRequest.newContext(apiSessionOptions(baseURL, session));
	context.on('close', () => void request.dispose());
	return { page, context, request };
}

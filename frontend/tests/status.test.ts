import { describe, expect, it } from 'vitest';
import {
	browserCheckOf,
	countStatuses,
	detailUnavailable,
	formatObservedValue,
	readinessOf,
	readyDetailOf,
	releaseViewOf,
	safeNotesUrl
} from '../src/lib/status';
import type { ReleaseResponse } from '../src/lib/api/client';
import { FILE_TOO_LARGE_MESSAGE, uploadErrorMessage } from '../src/lib/api/errors';

const res = (status: number) => new Response(null, { status });

describe('readinessOf', () => {
	it('reads pass from a 200', () => {
		expect(readinessOf({ data: { status: 'pass' }, response: res(200) })).toBe('pass');
	});

	it('treats a 503 body as the fail state', () => {
		expect(readinessOf({ error: { status: 'fail' }, response: res(503) })).toBe('fail');
		expect(readinessOf({ error: undefined, response: res(503) })).toBe('fail');
	});

	it('returns null for an unusable answer', () => {
		expect(readinessOf({ error: { detail: 'x' }, response: res(500) })).toBeNull();
		expect(readinessOf({ data: {}, response: res(200) })).toBeNull();
	});
});

describe('readyDetailOf', () => {
	const report = { status: 'fail', checks: { 'database:ping': [] } };

	it('accepts the report from a 200 or a 503', () => {
		expect(readyDetailOf({ data: report })).toBe(report);
		expect(readyDetailOf({ error: report })).toBe(report);
	});

	it('ignores a problem body', () => {
		expect(readyDetailOf({ error: { detail: 'Forbidden' } })).toBeNull();
	});
});

describe('detailUnavailable', () => {
	it('is true when the call threw or got no response', () => {
		expect(detailUnavailable(null)).toBe(true);
		expect(detailUnavailable({ error: undefined })).toBe(true);
	});

	it('is true for a 503 without a report', () => {
		expect(detailUnavailable({ error: { status: 503 }, response: res(503) })).toBe(true);
	});

	it('is false for a report, including a failing one', () => {
		const report = { status: 'fail', checks: {} };
		expect(detailUnavailable({ data: report, response: res(200) })).toBe(false);
		expect(detailUnavailable({ error: report, response: res(503) })).toBe(false);
	});

	it('is false for other refusals', () => {
		expect(detailUnavailable({ error: { detail: 'x' }, response: res(401) })).toBe(false);
	});
});

describe('countStatuses', () => {
	it('counts each status and the total', () => {
		const counts = countStatuses([
			{ status: 'pass' },
			{ status: 'pass' },
			{ status: 'warn' },
			{ status: 'fail' }
		]);
		expect(counts).toEqual({ total: 4, pass: 2, warn: 1, fail: 1 });
	});

	it('keeps the parts adding up to the total for known statuses', () => {
		const counts = countStatuses([{ status: 'warn' }, { status: 'warn' }]);
		expect(counts.pass + counts.warn + counts.fail).toBe(counts.total);
	});

	it('counts an unknown status in the total only', () => {
		expect(countStatuses([{ status: 'odd' }])).toEqual({ total: 1, pass: 0, warn: 0, fail: 0 });
	});

	it('handles no observations', () => {
		expect(countStatuses([])).toEqual({ total: 0, pass: 0, warn: 0, fail: 0 });
	});
});

describe('formatObservedValue', () => {
	it('appends the unit', () => {
		expect(formatObservedValue(42, 'percent')).toBe('42%');
		expect(formatObservedValue(12, 'ms')).toBe('12 ms');
		expect(formatObservedValue(41.7, 'GiB')).toBe('41.70 GiB');
		expect(formatObservedValue(512, 'bytes')).toBe('512 B');
		expect(formatObservedValue(52428800, 'bytes')).toBe('50.0 MiB');
		expect(formatObservedValue(1610612736, 'bytes')).toBe('1.5 GiB');
		expect(formatObservedValue(1048575, 'bytes')).toBe('1.0 MiB');
	});

	it('presents storage states in plain language', () => {
		expect(formatObservedValue('writable', 'state')).toBe('Writable');
		expect(formatObservedValue('not-writable', 'state')).toBe('Not writable');
		expect(formatObservedValue('missing', 'state')).toBe('Missing');
	});

	it('presents worker heartbeat states in plain language', () => {
		expect(formatObservedValue('running', 'state')).toBe('Running');
		expect(formatObservedValue('stale', 'state')).toBe('No recent heartbeat');
		expect(formatObservedValue('unknown', 'state')).toBe('Unknown');
	});

	it('says nothing unusual rather than zero when no request was flagged', () => {
		expect(formatObservedValue(0, 'flagged requests')).toBe('Nothing unusual in the last hour');
	});

	it('counts flagged requests, singular for one', () => {
		expect(formatObservedValue(3, 'flagged requests')).toBe('3 flagged requests in the last hour');
		expect(formatObservedValue(1, 'flagged requests')).toBe('1 flagged request in the last hour');
	});

	it('prints a bare value for other units', () => {
		expect(formatObservedValue(7, undefined)).toBe('7');
		expect(formatObservedValue('ok', 'other')).toBe('ok');
	});
});

describe('uploadErrorMessage', () => {
	it('names a too-large file on 413', () => {
		expect(uploadErrorMessage({ error: '', response: res(413) })).toBe(FILE_TOO_LARGE_MESSAGE);
	});

	it('shows the server detail for other failures', () => {
		expect(
			uploadErrorMessage({ error: { detail: 'Image is too large.' }, response: res(400) })
		).toBe('Image is too large.');
	});

	it('says offline without a response', () => {
		expect(uploadErrorMessage({ error: undefined, response: undefined })).toMatch(/offline/);
	});
});

describe('browserCheckOf', () => {
	const body = {
		status: 'warn',
		sec_fetch_site: 'same-origin',
		origin: 'https://public.example',
		seen_origin: 'http://10.0.0.5:8000',
		output: 'check the proxy'
	};

	it('reads the report from a 200', () => {
		expect(browserCheckOf({ data: body, response: res(200) })).toEqual({
			state: 'warn',
			output: 'check the proxy',
			origin: 'https://public.example',
			seenOrigin: 'http://10.0.0.5:8000'
		});
	});

	it('fills the optional fields with null', () => {
		const { output, origin, ...rest } = body;
		void output;
		void origin;
		expect(browserCheckOf({ data: { ...rest, status: 'pass' }, response: res(200) })).toEqual({
			state: 'pass',
			output: null,
			origin: null,
			seenOrigin: 'http://10.0.0.5:8000'
		});
	});

	it('reads a csrf_failed 403 as removed headers', () => {
		const error = { type: 'https://menagerist.example/problems/csrf_failed' };
		expect(browserCheckOf({ error, response: res(403) })).toEqual({ state: 'stripped' });
	});

	it('does not blame the headers for a permission 403, other errors or no answer', () => {
		const permission = { type: 'https://menagerist.example/problems/forbidden' };
		expect(browserCheckOf({ error: permission, response: res(403) })).toEqual({
			state: 'unavailable'
		});
		expect(browserCheckOf({ error: { type: 'csrf_failed' }, response: res(500) })).toEqual({
			state: 'unavailable'
		});
		expect(browserCheckOf({ error: undefined, response: null })).toEqual({ state: 'unavailable' });
	});
});

describe('formatObservedValue for CORS', () => {
	it('reads the open-origins flag as words', () => {
		expect(formatObservedValue(0, 'open origins')).toBe('Listed origins only');
		expect(formatObservedValue(1, 'open origins')).toBe('Any origin allowed');
	});
});

describe('formatObservedValue for the outbound proxy', () => {
	it('says no proxy is used when none is set', () => {
		expect(formatObservedValue(null, 'proxy')).toBe('Not used');
		expect(formatObservedValue(undefined, 'proxy')).toBe('Not used');
	});

	it('names the proxy that is used', () => {
		expect(formatObservedValue('proxy.example:3128', 'proxy')).toBe('Through proxy.example:3128');
	});

	it('counts the NO_PROXY entries, singular for one', () => {
		expect(formatObservedValue(0, 'exempt hosts')).toBe('No exemptions');
		expect(formatObservedValue(1, 'exempt hosts')).toBe('1 entry skips the proxy');
		expect(formatObservedValue(3, 'exempt hosts')).toBe('3 entries skip the proxy');
	});

	it('counts jobs needing attention, singular for one', () => {
		expect(formatObservedValue(0, 'jobs')).toBe('None');
		expect(formatObservedValue(1, 'jobs')).toBe('1 job');
		expect(formatObservedValue(3, 'jobs')).toBe('3 jobs');
		expect(formatObservedValue(0, 'warnings')).toBe('None');
		expect(formatObservedValue(1, 'warnings')).toBe('1 warning');
	});

	it('counts sign-in locks', () => {
		expect(formatObservedValue(0, 'locked')).toBe('None locked');
		expect(formatObservedValue(2, 'locked')).toBe('2 locked');
	});
});

describe('releaseViewOf', () => {
	const base: ReleaseResponse = { channel: 'stable', provider: 'github', status: 'unknown' };
	const newer: ReleaseResponse = {
		...base,
		status: 'update_available',
		latest_version: '0.2026.11.0',
		title: 'Spring clean',
		url: 'https://github.com/o/r/releases/tag/0.2026.11.0',
		published_at: '2026-11-01T12:00:00Z',
		checked_at: '2026-11-02T03:00:00Z',
		last_attempt_at: '2026-11-02T03:00:00Z'
	};

	it('calls out an available update and links the release notes', () => {
		const view = releaseViewOf(newer);
		expect(view.tone).toBe('attention');
		expect(view.badge).toBe('Update available');
		expect(view.summary).toContain('0.2026.11.0');
		expect(view.notesUrl).toBe(newer.url);
		expect(view.rows.map((row) => row.label)).toEqual([
			'Channel',
			'Latest release',
			'Title',
			'Published',
			'Last checked'
		]);
		expect(view.failureNote).toBeNull();
	});

	it('shows the installed version when it is known', () => {
		const labels = (installed?: string) =>
			releaseViewOf(newer, installed).rows.map((row) => row.label);
		expect(labels('0.2026.10.0')).toEqual([
			'Channel',
			'Installed',
			'Latest release',
			'Title',
			'Published',
			'Last checked'
		]);
		expect(releaseViewOf(newer, '0.2026.10.0').rows[1]?.value).toBe('0.2026.10.0');
		expect(labels()).not.toContain('Installed');
	});

	it('leaves the title out when it is only the tag again', () => {
		const view = releaseViewOf({ ...newer, title: newer.latest_version });
		expect(view.rows.map((row) => row.label)).not.toContain('Title');
	});

	it('shows a v-prefixed tag like the installed version and keeps only the release name as title', () => {
		const view = releaseViewOf(
			{ ...newer, latest_version: 'v0.2026.11.0', title: 'v0.2026.11.0 - Pocket Rocket' },
			'0.2026.11.0'
		);
		expect(view.rows.find((row) => row.label === 'Latest release')?.value).toBe('0.2026.11.0');
		expect(view.rows.find((row) => row.label === 'Title')).toMatchObject({
			value: 'Pocket Rocket',
			plain: true
		});
		const bare = releaseViewOf({ ...newer, latest_version: 'v0.2026.11.0', title: 'v0.2026.11.0' });
		expect(bare.rows.map((row) => row.label)).not.toContain('Title');
	});

	it('says up to date only when a check confirmed it', () => {
		expect(releaseViewOf({ ...newer, status: 'up_to_date' }).tone).toBe('ok');
		const never = releaseViewOf(base);
		expect(never.badge).toBe('Not checked yet');
		expect(never.tone).toBe('neutral');
		expect(never.notesUrl).toBeNull();
	});

	it('does not call a development build out of date', () => {
		const view = releaseViewOf({ ...newer, status: 'development' });
		expect(view.badge).toBe('Development build');
		expect(view.tone).toBe('neutral');
		expect(view.summary).toContain('cannot be compared');
	});

	it('describes a build that is ahead and a channel with no release', () => {
		expect(releaseViewOf({ ...newer, status: 'ahead' }).badge).toBe(
			'Newer than the latest release'
		);
		expect(releaseViewOf({ ...base, status: 'no_release' }).badge).toBe('No releases yet');
	});

	it('shows a failure beside the last good result, with the attempt time', () => {
		const view = releaseViewOf({
			...newer,
			last_attempt_at: '2026-11-03T03:00:00Z',
			failure: 'rate_limited'
		});
		expect(view.badge).toBe('Update available');
		expect(view.failureNote).toMatch(/limiting requests/);
		expect(view.rows.map((row) => row.label)).toContain('Last attempt');
	});

	it('reports a first check that failed as failed, not as unchecked', () => {
		const view = releaseViewOf({
			...base,
			last_attempt_at: '2026-11-03T03:00:00Z',
			failure: 'network'
		});
		expect(view.badge).toBe('Check failed');
		expect(view.failureNote).toBe('GitHub could not be reached.');
	});

	it('marks a prerelease and shows the channel in words', () => {
		const view = releaseViewOf({
			...newer,
			channel: 'preview',
			latest_version: '0.2026.12.0rc1',
			prerelease: true
		});
		expect(view.rows[0]).toEqual({ label: 'Channel', value: 'Preview' });
		expect(view.rows[1]?.value).toBe('0.2026.12.0rc1 (prerelease)');
	});
});

describe('safeNotesUrl', () => {
	it('allows only GitHub pages', () => {
		expect(safeNotesUrl('https://github.com/o/r/releases/tag/1')).toBe(
			'https://github.com/o/r/releases/tag/1'
		);
		expect(safeNotesUrl('https://evil.example/x')).toBeNull();
		expect(safeNotesUrl('javascript:alert(1)')).toBeNull();
		expect(safeNotesUrl('http://github.com/o/r')).toBeNull();
		expect(safeNotesUrl(null)).toBeNull();
		expect(safeNotesUrl(undefined)).toBeNull();
	});
});

describe('releaseViewOf for a development build', () => {
	const dev: ReleaseResponse = {
		channel: 'stable',
		provider: 'github',
		status: 'development',
		latest_version: '0.2026.10.0',
		url: 'https://github.com/o/r/releases/tag/0.2026.10.0',
		checked_at: '2026-11-02T03:00:00Z'
	};

	it('says a build at edge revision is the current edge', () => {
		const view = releaseViewOf({
			...dev,
			edge: { status: 'current', installed_revision: 'c75e612', edge_revision: 'c75e612' }
		});

		expect(view.tone).toBe('ok');
		expect(view.badge).toBe('Current edge build');
		expect(view.summary).toBe('This is the current edge build.');
		expect(view.compareUrl).toBeNull();
		expect(view.rows).toContainEqual({ label: 'Edge build', value: 'c75e612' });
	});

	it('names both revisions and links the comparison when behind edge', () => {
		const view = releaseViewOf({
			...dev,
			edge: {
				status: 'behind',
				installed_revision: 'c75e612',
				edge_revision: '9fa1e22',
				compare_url: 'https://github.com/o/r/compare/c75e612...9fa1e22'
			}
		});

		expect(view.tone).toBe('attention');
		expect(view.badge).toBe('Newer edge build');
		expect(view.summary).toContain('c75e612 → 9fa1e22');
		expect(view.compareUrl).toBe('https://github.com/o/r/compare/c75e612...9fa1e22');
	});

	it('keeps the old wording when edge could not be read', () => {
		const view = releaseViewOf({ ...dev, edge: { status: 'unknown' } });

		expect(view.badge).toBe('Development build');
		expect(view.summary).toContain('cannot be compared with releases');
		expect(view.rows.map((row) => row.label)).not.toContain('Edge build');
	});

	it('keeps the old wording when the API sends no edge at all', () => {
		const view = releaseViewOf(dev);

		expect(view.badge).toBe('Development build');
		expect(view.compareUrl).toBeNull();
	});

	it('never links a comparison that is not a GitHub page', () => {
		const view = releaseViewOf({
			...dev,
			edge: {
				status: 'behind',
				installed_revision: 'c75e612',
				edge_revision: '9fa1e22',
				compare_url: 'https://evil.example/compare'
			}
		});

		expect(view.compareUrl).toBeNull();
	});
});

describe('releaseViewOf when the deployment turns checks off', () => {
	const base: ReleaseResponse = { channel: 'stable', provider: 'github', status: 'unknown' };

	it('says so and does not invite a check that cannot be made', () => {
		const view = releaseViewOf(base, '0.2026.10.0', false);

		expect(view.checksEnabled).toBe(false);
		expect(view.badge).toBe('Checks turned off');
		expect(view.summary).toContain('turned off by this deployment');
		expect(view.summary).not.toContain('Check now');
	});

	it('keeps the last stored answer but warns it may be stale', () => {
		const view = releaseViewOf(
			{
				...base,
				status: 'update_available',
				latest_version: '0.2026.11.0',
				checked_at: '2026-11-02T03:00:00Z'
			},
			'0.2026.10.0',
			false
		);

		expect(view.summary).toContain('0.2026.11.0');
		expect(view.summary).toContain('may be out of date');
	});

	it('reports checks as on by default', () => {
		expect(releaseViewOf(base).checksEnabled).toBe(true);
	});
});

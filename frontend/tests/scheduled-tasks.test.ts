import { describe, expect, it } from 'vitest';
import type { JobResponse, ProgressSnapshotResponse } from '$lib/api/client';
import {
	defaultRows,
	describeArguments,
	describeRequirements,
	editableInputs,
	inputSchema,
	runArguments,
	runResultText,
	isActive,
	lastRunLabel,
	nextRunLabel,
	runDuration,
	runProgressText,
	runStatusLabel,
	runTone,
	scheduleLabel,
	startedByHand,
	jobId,
	jobKeyFromHash
} from '$lib/scheduled-tasks';

const job = (over: Partial<JobResponse> = {}): JobResponse => ({
	job_key: 'backup.create',
	title: 'Back up everything',
	description: 'Saves a full copy.',
	lane: 'heavy',
	overlap: 'coalesce',
	missed_run: 'run_once',
	run_now_allowed: true,
	confirm_required: false,
	schedule: '0 3 * * *',
	schedule_key: 'backup.schedule',
	next_run_at: '2026-10-29T03:00:00Z',
	active_run: null,
	last_run: null,
	...over
});

describe('run states', () => {
	it('labels every state in plain language', () => {
		expect(runStatusLabel('queued')).toBe('Waiting for a turn');
		expect(runStatusLabel('running')).toBe('Running');
		expect(runStatusLabel('succeeded')).toBe('Finished');
		expect(runStatusLabel('failed')).toBe("Didn't finish");
		expect(runStatusLabel('skipped')).toBe('Skipped');
		expect(runStatusLabel('abandoned')).toBe('Interrupted');
	});

	it('groups states by tone and activity', () => {
		expect(runTone('running')).toBe('working');
		expect(runTone('queued')).toBe('working');
		expect(runTone('succeeded')).toBe('good');
		expect(runTone('failed')).toBe('bad');
		expect(runTone('abandoned')).toBe('bad');
		expect(runTone('skipped')).toBe('neutral');
		expect(isActive('queued')).toBe(true);
		expect(isActive('running')).toBe(true);
		expect(isActive('succeeded')).toBe(false);
	});
});

describe('next run', () => {
	const format = (iso: string) => `at ${iso}`;

	it('formats a scheduled time', () => {
		expect(nextRunLabel(job(), format)).toBe('at 2026-10-29T03:00:00Z');
	});

	it('says when a task only runs by hand', () => {
		expect(nextRunLabel(job({ schedule: null, next_run_at: null }), format)).toBe(
			'Runs when you start it'
		);
	});

	it('says a switched-off or fixed task is not scheduled', () => {
		expect(
			nextRunLabel(job({ schedule: null, next_run_at: null, run_now_allowed: false }), format)
		).toBe('Not scheduled');
		expect(nextRunLabel(job({ next_run_at: null }), format)).toBe('Not scheduled');
	});
});

describe('run details', () => {
	it('shows durations compactly', () => {
		const at = (s: number) => new Date(Date.UTC(2026, 9, 28, 3, 0, s)).toISOString();
		expect(runDuration({ started_at: at(0), finished_at: at(8) })).toBe('8 s');
		expect(runDuration({ started_at: at(0), finished_at: at(68) })).toBe('1 min 8 s');
		expect(runDuration({ started_at: at(0), finished_at: at(120) })).toBe('2 min');
		expect(runDuration({ started_at: at(0), finished_at: at(3600 + 300) })).toBe('1 h 5 min');
		expect(runDuration({ started_at: at(0), finished_at: at(7200) })).toBe('2 h');
	});

	it('has no duration until the run has started and finished', () => {
		expect(runDuration({ started_at: null, finished_at: null })).toBeNull();
		expect(runDuration({ started_at: '2026-10-28T03:00:00Z', finished_at: null })).toBeNull();
	});

	it('knows a person started a run', () => {
		expect(startedByHand({ requested_by: 'u1' })).toBe(true);
		expect(startedByHand({ requested_by: null })).toBe(false);
	});
});

describe('schedule label', () => {
	const explain = (expression: string) =>
		expression === '0 3 * * *' ? 'Every day at 03:00' : null;

	it('puts a schedule in words, falling back to the expression itself', () => {
		expect(scheduleLabel(job(), explain)).toBe('Every day at 03:00');
		expect(scheduleLabel(job({ schedule: '5 4 * * 1' }), explain)).toBe('5 4 * * 1');
	});

	it('says Off for a schedulable task with none, and otherwise how it runs', () => {
		expect(scheduleLabel(job({ schedule: null }), explain)).toBe('Off');
		expect(scheduleLabel(job({ schedule: null, schedule_key: null }), explain)).toBe(
			'Only when started'
		);
		expect(
			scheduleLabel(job({ schedule: null, schedule_key: null, run_now_allowed: false }), explain)
		).toBe('Not scheduled');
	});
});

describe('last run label', () => {
	it('uses when it started, or when it was due if it never did', () => {
		const format = (iso: string) => `at ${iso}`;
		expect(lastRunLabel({ started_at: '2026-10-28T03:00:02Z', scheduled_for: 'x' }, format)).toBe(
			'at 2026-10-28T03:00:02Z'
		);
		expect(lastRunLabel({ started_at: null, scheduled_for: '2026-10-28T03:00:00Z' }, format)).toBe(
			'at 2026-10-28T03:00:00Z'
		);
	});
});

describe('run progress text', () => {
	const progress = (over: Partial<ProgressSnapshotResponse> = {}): ProgressSnapshotResponse => ({
		phases: [
			{
				key: 'media',
				label: 'Saving photos and files',
				state: 'running',
				done: 3,
				total: 10,
				unit: 'count'
			}
		],
		message: null,
		percent: 55,
		outcome: 'running',
		...over
	});

	it('names the phase a running job is in, with counts', () => {
		expect(runProgressText({ status: 'running', progress: progress() })).toBe(
			'Saving photos and files (3 of 10)'
		);
	});

	it('says where a job that did not finish stopped', () => {
		const failed = progress({ outcome: 'failed' });
		expect(runProgressText({ status: 'failed', progress: failed })).toBe(
			'Stopped while saving photos and files'
		);
		expect(runProgressText({ status: 'abandoned', progress: failed })).toBe(
			'Stopped while saving photos and files'
		);
	});

	it('has nothing to add for a run that never reported or has finished', () => {
		expect(runProgressText({ status: 'running', progress: null })).toBeNull();
		expect(runProgressText({ status: 'running', progress: progress({ phases: [] }) })).toBeNull();
		expect(runProgressText({ status: 'succeeded', progress: progress() })).toBeNull();
		expect(runProgressText({ status: 'queued', progress: progress() })).toBeNull();
	});
});

describe('job links', () => {
	it('names a task row by its key and reads the key back from the fragment', () => {
		expect(jobId('nightly_backup')).toBe('job-nightly_backup');
		expect(jobKeyFromHash('#job-nightly_backup')).toBe('nightly_backup');
		expect(jobKeyFromHash('job-a%20b')).toBe('a b');
	});
	it('ignores other fragments and bad escapes', () => {
		expect(jobKeyFromHash('')).toBeNull();
		expect(jobKeyFromHash('#job-')).toBeNull();
		expect(jobKeyFromHash('#setting-a')).toBeNull();
		expect(jobKeyFromHash('#job-%E0%A4%A')).toBeNull();
	});
});

const purge = {
	inputs: {
		type: 'object',
		properties: {
			dry_run: { type: 'boolean', title: 'Dry run', default: false },
			older_than_days: { type: 'number', title: 'Older than (days)', multipleOf: 1, default: 0 }
		}
	},
	run_now_requires: { dry_run: true }
};

describe('run options', () => {
	it('has no form for a task without inputs', () => {
		expect(inputSchema({ inputs: null, run_now_requires: {} })).toBeNull();
		expect(inputSchema({ run_now_requires: {} })).toBeNull();
		expect(editableInputs({ inputs: null, run_now_requires: {} })).toEqual([]);
	});

	it('leaves out the inputs a manual run fixes', () => {
		expect(editableInputs(purge)).toEqual(['older_than_days']);
		expect(describeRequirements(purge)).toBe('Dry run: Yes');
	});

	it('starts the form at the defaults', () => {
		expect(defaultRows(purge)).toEqual([{ key: 'older_than_days', kind: 'number', value: '0' }]);
	});

	it('sends the chosen values with the fixed ones', () => {
		expect(runArguments(purge, [{ key: 'older_than_days', value: '7' }])).toEqual({
			older_than_days: 7,
			dry_run: true
		});
	});

	it('words only what differs from the defaults', () => {
		expect(describeArguments(purge, { dry_run: true, older_than_days: 7 })).toBe(
			'Dry run: Yes, Older than (days): 7'
		);
		expect(describeArguments(purge, { dry_run: false, older_than_days: 0 })).toBeNull();
		expect(describeArguments(purge, {})).toBeNull();
		expect(describeArguments({ inputs: null, run_now_requires: {} }, { a: 1 })).toBeNull();
	});

	it('shows what a run did when the task said', () => {
		expect(runResultText({ result: { message: 'Would remove 2 items.', counts: {} } })).toBe(
			'Would remove 2 items.'
		);
		expect(runResultText({ result: null })).toBeNull();
		expect(runResultText({})).toBeNull();
	});
});

import { describe, it, expect } from 'vitest';
import type { SettingResponse } from '../src/lib/api/client';
import { coreForProp } from '../src/lib/field-types';
import {
	choicesOf,
	coerce,
	formProp,
	groupOfSetting,
	groupSettings,
	isChanged,
	lockedNote,
	pickSection,
	restartNote,
	schemaProperties,
	settingId,
	settingKeyFromHash,
	sourceLabel,
	staleNote,
	updateBody
} from '../src/lib/settings-form';

function setting(over: Partial<SettingResponse>): SettingResponse {
	return {
		key: 'backup.schedule',
		group: 'backup',
		group_title: 'Backups',
		section_title: null,
		title: 'Backup schedule',
		description: null,
		value: '0 3 * * *',
		source: 'default',
		locked: false,
		env_name: 'MENAGERIST_BACKUP_SCHEDULE',
		restart_required: false,
		stored_invalid: false,
		hidden: false,
		...over
	};
}

describe('grouping', () => {
	it('keeps groups in the order they first appear', () => {
		const groups = groupSettings([
			setting({ key: 'backup.schedule' }),
			setting({
				key: 'scheduler.run_history_per_job',
				group: 'scheduler',
				group_title: 'Scheduled tasks'
			}),
			setting({ key: 'backup.other' })
		]);
		expect(groups.map((g) => [g.group, g.items.map((i) => i.key)])).toEqual([
			['backup', ['backup.schedule', 'backup.other']],
			['scheduler', ['scheduler.run_history_per_job']]
		]);
		expect(groups.map((g) => g.label)).toEqual(['Backups', 'Scheduled tasks']);
	});

	const source = (key: string, group: string, title: string) =>
		setting({ key, group, group_title: title, section_title: 'Enrichment sources' });

	it('gathers the groups of one section under its heading, at its first group', () => {
		const groups = groupSettings([
			source('enrichment_open_library.enabled', 'enrichment_open_library', 'Open Library'),
			setting({ key: 'media.max', group: 'media', group_title: 'Media' }),
			source('enrichment_tmdb.enabled', 'enrichment_tmdb', 'TMDB'),
			source('enrichment_tmdb.token', 'enrichment_tmdb', 'TMDB')
		]);

		expect(groups.map((g) => [g.group, g.label, g.items.length])).toEqual([
			['enrichment-sources', 'Enrichment sources', 3],
			['media', 'Media', 1]
		]);
		expect(groups[0].parts.map((p) => [p.group, p.label, p.items.length])).toEqual([
			['enrichment_open_library', 'Open Library', 1],
			['enrichment_tmdb', 'TMDB', 2]
		]);
	});

	it('gives a group on its own one part, named as the group is', () => {
		const [only] = groupSettings([setting({})]);
		expect(only.parts.map((p) => [p.group, p.label])).toEqual([['backup', 'Backups']]);
	});
});

describe('schema', () => {
	it('reads the properties of the schema document', () => {
		expect(schemaProperties({ properties: { a: { type: 'string' } } })).toEqual({
			a: { type: 'string' }
		});
		expect(schemaProperties(null)).toEqual({});
		expect(schemaProperties({ properties: 3 })).toEqual({});
	});

	it('turns an integer into a whole number the widgets know', () => {
		const prop = formProp({ type: 'integer', minimum: 1, title: 'Runs' });
		expect(prop).toMatchObject({ type: 'number', multipleOf: 1, minimum: 1, title: 'Runs' });
	});

	it('leaves other properties alone, including their hints', () => {
		const prop = { type: 'string', 'x-menagerist': { kind: 'cron' }, title: 'Schedule' };
		expect(formProp(prop)).toEqual(prop);
	});
});

describe('notes', () => {
	it('labels where a value came from', () => {
		expect(sourceLabel({ source: 'env' })).toBe('Set by your deployment');
		expect(sourceLabel({ source: 'instance' })).toBe('Changed here');
		expect(sourceLabel({ source: 'default' })).toBe('Default');
		expect(sourceLabel({ source: 'env_default' })).toBe("This server's default");
	});

	it('names the variable when the deployment sets a value', () => {
		expect(lockedNote({ locked: true, env_name: 'MENAGERIST_BACKUP_SCHEDULE' })).toBe(
			'Your deployment sets this (MENAGERIST_BACKUP_SCHEDULE). Remove it there to change it here.'
		);
		expect(lockedNote({ locked: true, env_name: null })).toMatch(/^Your deployment sets this\./);
		expect(lockedNote({ locked: false, env_name: 'X' })).toBeNull();
	});

	it('mentions a restart or a stale saved value only when it applies', () => {
		expect(restartNote({ restart_required: true })).toMatch(/restart/);
		expect(restartNote({ restart_required: false })).toBeNull();
		expect(staleNote({ stored_invalid: true })).toMatch(/default is in use/);
		expect(staleNote({ stored_invalid: false })).toBeNull();
	});
});

describe('coerce', () => {
	const runs = formProp({ type: 'integer', minimum: 1, title: 'Runs' });
	const schedule = formProp({ type: 'string', title: 'Schedule' });

	it('reads a number typed as text', () => {
		expect(coerce(runs, '100')).toEqual({ ok: true, value: 100 });
		expect(coerce(runs, ' 7 ')).toEqual({ ok: true, value: 7 });
		expect(coerce(runs, 12)).toEqual({ ok: true, value: 12 });
	});

	it('explains a number that will not do', () => {
		expect(coerce(runs, '')).toEqual({ ok: false, message: 'Enter a number.' });
		expect(coerce(runs, 'many')).toEqual({ ok: false, message: 'Enter a number.' });
		expect(coerce(runs, '2.5')).toEqual({ ok: false, message: 'Use a whole number.' });
		expect(coerce(runs, '0')).toEqual({ ok: false, message: 'Must be at least 1.' });
		expect(coerce(formProp({ type: 'number', maximum: 5 }), '6')).toEqual({
			ok: false,
			message: 'Must be at most 5.'
		});
	});

	it('trims a schedule and lets it be empty, which means off', () => {
		expect(coerce(schedule, ' 0 3 * * * ')).toEqual({ ok: true, value: '0 3 * * *' });
		expect(coerce(schedule, '')).toEqual({ ok: true, value: '' });
		expect(coerce(schedule, 5).ok).toBe(false);
	});

	it("accepts only one of a choice setting's options", () => {
		const channel = formProp({ type: 'string', enum: ['stable', 'preview'], title: 'Channel' });
		expect(coerce(channel, 'preview')).toEqual({ ok: true, value: 'preview' });
		expect(coerce(channel, 'nightly')).toEqual({
			ok: false,
			message: 'Choose one of the options.'
		});
		expect(coerce(channel, '').ok).toBe(false);
		expect(choicesOf(channel)).toEqual(['stable', 'preview']);
		// The page needs no widget of its own: the existing choice field renders it.
		expect(coreForProp(channel)?.kind).toBe('choice');
		expect(choicesOf(schedule)).toBeNull();
	});

	it('reads the true and false the toggle hands back as booleans', () => {
		// The boolean field's toggle and checkbox write 'true' and 'false' (item values are stored
		// that way); a setting is saved as a real boolean.
		const prop = formProp({ type: 'boolean' });

		expect(coerce(prop, 'true')).toEqual({ ok: true, value: true });
		expect(coerce(prop, 'false')).toEqual({ ok: true, value: false });
		expect(coerce(prop, '').ok).toBe(false);
		expect(coerce(prop, 'maybe').ok).toBe(false);
	});

	it('sees a toggled boolean as a change only when it differs from what is saved', () => {
		const prop = formProp({ type: 'boolean' });

		expect(isChanged(prop, false, 'true')).toBe(true);
		expect(isChanged(prop, true, 'true')).toBe(false);
		expect(isChanged(prop, false, 'false')).toBe(false);
		expect(isChanged(prop, true, 'false')).toBe(true);
	});

	it('passes booleans and lists of strings through', () => {
		expect(coerce(formProp({ type: 'boolean' }), true)).toEqual({ ok: true, value: true });
		expect(coerce(formProp({ type: 'boolean' }), 'yes').ok).toBe(false);
		const list = formProp({ type: 'array', items: { type: 'string' } });
		expect(coerce(list, ['a', 'b'])).toEqual({ ok: true, value: ['a', 'b'] });
		expect(coerce(list, ['a', 1]).ok).toBe(false);
	});
});

describe('change tracking', () => {
	const runs = formProp({ type: 'integer', minimum: 1 });

	it('is unchanged when the draft means the current value', () => {
		expect(isChanged(runs, 100, '100')).toBe(false);
		expect(isChanged(runs, 100, '101')).toBe(true);
	});

	it('counts a draft that cannot be read as a change, so the error shows', () => {
		expect(isChanged(runs, 100, '')).toBe(true);
	});

	it('compares lists by content', () => {
		const list = formProp({ type: 'array', items: { type: 'string' } });
		expect(isChanged(list, ['a'], ['a'])).toBe(false);
		expect(isChanged(list, ['a'], ['b'])).toBe(true);
	});
});

describe('update body', () => {
	it('names one setting inside the values wrapper', () => {
		expect(updateBody('backup.schedule', '0 4 * * *')).toEqual({
			values: { 'backup.schedule': '0 4 * * *' }
		});
	});
});

describe('sections', () => {
	const groups = groupSettings([
		setting({ key: 'backup.schedule' }),
		setting({ key: 'media.max', group: 'media' }),
		setting({ key: 'scheduler.keep', group: 'scheduler' })
	]);

	it('shows the section asked for', () => {
		expect(pickSection(groups, 'media')).toBe('media');
	});

	it('finds the section holding a group, so a link to one source opens the shared section', () => {
		const shared = groupSettings([
			setting({}),
			setting({
				key: 'enrichment_tmdb.enabled',
				group: 'enrichment_tmdb',
				group_title: 'TMDB',
				section_title: 'Enrichment sources'
			})
		]);
		expect(pickSection(shared, 'enrichment_tmdb')).toBe('enrichment-sources');
		expect(pickSection(shared, null, 'enrichment_tmdb')).toBe('enrichment-sources');
		expect(pickSection(shared, 'enrichment-sources')).toBe('enrichment-sources');
	});

	it('falls back to the section holding a linked setting, then to the first', () => {
		expect(pickSection(groups, null, 'scheduler')).toBe('scheduler');
		expect(pickSection(groups, 'nope', 'scheduler')).toBe('scheduler');
		expect(pickSection(groups, 'nope', 'also-nope')).toBe('backup');
		expect(pickSection(groups, null)).toBe('backup');
	});

	it('prefers the asked-for section over the linked setting', () => {
		expect(pickSection(groups, 'media', 'scheduler')).toBe('media');
	});

	it('gives an empty name when there are no settings', () => {
		expect(pickSection([], 'media')).toBe('');
	});

	it('finds the group of a setting', () => {
		const items = [setting({ key: 'a.b', group: 'a' })];
		expect(groupOfSetting(items, 'a.b')).toBe('a');
		expect(groupOfSetting(items, 'x')).toBeNull();
		expect(groupOfSetting(items, null)).toBeNull();
	});

	it('round-trips a setting key through its element id and URL fragment', () => {
		expect(settingId('backup.keep_last')).toBe('setting-backup.keep_last');
		expect(settingKeyFromHash('#setting-backup.keep_last')).toBe('backup.keep_last');
		expect(settingKeyFromHash('setting-a%20b')).toBe('a b');
	});

	it('ignores fragments that do not name a setting', () => {
		expect(settingKeyFromHash('')).toBeNull();
		expect(settingKeyFromHash('#top')).toBeNull();
		expect(settingKeyFromHash('#setting-')).toBeNull();
		expect(settingKeyFromHash('#setting-%E0%A4%A')).toBeNull();
	});
});

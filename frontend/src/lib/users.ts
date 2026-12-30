import { formatDateTime, formatRelativeTime, formatTime } from '$lib/format-date';
import { displayNameProblem } from '$lib/auth';

/** Whether a sign-in lockout is still running at `now`. */
export function isLocked(lockedUntil: string | null | undefined, now: Date = new Date()): boolean {
	if (!lockedUntil) return false;
	const until = new Date(lockedUntil).getTime();
	return !isNaN(until) && until > now.getTime();
}

/** "Locked until 14:05", in the person's chosen time zone and clock. */
export function lockedLabel(lockedUntil: string): string {
	const date = new Date(lockedUntil);
	if (isNaN(date.getTime())) return 'Locked';
	return `Locked until ${formatTime(date)}`;
}

/** One kind of sign-in lock, as `GET /users/locks` counts it. */
export interface LockGroup {
	count: number;
	first_ends_at?: string | null;
	last_ends_at?: string | null;
}

/** The locks that belong to no account, as the Users page lists them. */
export interface LockRow {
	key: 'unknown_names' | 'addresses' | 'browsers';
	label: string;
	count: number;
	ends: string;
}

const LOCK_ROWS: { key: LockRow['key']; one: string; many: string }[] = [
	{
		key: 'unknown_names',
		one: 'sign-in name matching no account',
		many: 'sign-in names matching no account'
	},
	{ key: 'addresses', one: 'client address', many: 'client addresses' },
	{ key: 'browsers', one: 'remembered browser', many: 'remembered browsers' }
];

/** "Ends at 14:05", or "Ends between 14:05 and 14:20" when several end apart. */
export function lockEnds(group: LockGroup): string {
	const first = group.first_ends_at;
	const last = group.last_ends_at ?? first;
	if (!first || !last) return '';
	const [from, to] = [formatTime(first), formatTime(last)];
	return from === to ? `Ends at ${from}` : `Ends between ${from} and ${to}`;
}

/** The kinds that have a lock now, worded with their count, in a fixed order. */
export function lockRows(locks: Record<LockRow['key'], LockGroup>): LockRow[] {
	return LOCK_ROWS.filter(({ key }) => locks[key].count > 0).map(({ key, one, many }) => {
		const count = locks[key].count;
		return {
			key,
			count,
			label: `${count} ${count === 1 ? one : many}`,
			ends: lockEnds(locks[key])
		};
	});
}

/** "Never" or a relative time such as "3 hours ago"; `title` is the full local date. */
export function lastSignIn(
	value: string | null | undefined,
	now: Date = new Date()
): { text: string; title?: string } {
	if (!value) return { text: 'Never' };
	if (isNaN(new Date(value).getTime())) return { text: 'Never' };
	return { text: formatRelativeTime(value, now), title: formatDateTime(value).local };
}

/** Decide whether to keep, reject, or save a display name change. */
export function renameDecision(
	current: string,
	draft: string
): { kind: 'unchanged' } | { kind: 'problem'; message: string } | { kind: 'save'; name: string } {
	const name = draft.trim();
	if (name === current) return { kind: 'unchanged' };
	const message = displayNameProblem(name);
	return message ? { kind: 'problem', message } : { kind: 'save', name };
}

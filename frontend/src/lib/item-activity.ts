import { formatRelativeTime } from '$lib/format-date';

/** What last happened to an item and how long ago: "Added 2 days ago", "Updated just now". */
export function itemActivity(
	item: { created_at: string; updated_at: string },
	now: Date = new Date()
): string {
	const verb = item.updated_at === item.created_at ? 'Added' : 'Updated';
	return `${verb} ${formatRelativeTime(item.updated_at, now)}`;
}

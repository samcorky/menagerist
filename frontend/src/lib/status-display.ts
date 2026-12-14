import type { Component } from 'svelte';
import {
	Activity,
	AlarmClock,
	BookOpen,
	CalendarClock,
	Clapperboard,
	Database,
	Gamepad2,
	Gauge,
	Globe,
	GitBranch,
	HardDrive,
	HeartPulse,
	Hourglass,
	ListOrdered,
	Lock,
	Music,
	Network,
	PackageCheck,
	Pencil,
	Server,
	ShieldCheck,
	TriangleAlert,
	UserSearch,
	Users,
	WandSparkles,
	Wrench
} from '@lucide/svelte';

export type StatusIconName =
	| 'activity'
	| 'book'
	| 'calendar'
	| 'database'
	| 'film'
	| 'game'
	| 'globe'
	| 'users'
	| 'gauge'
	| 'branch'
	| 'disk'
	| 'heartbeat'
	| 'overdue'
	| 'queue'
	| 'stuck'
	| 'failing'
	| 'locked'
	| 'music'
	| 'guessed'
	| 'network'
	| 'package'
	| 'pencil'
	| 'shield'
	| 'server'
	| 'wand'
	| 'wrench';

const ICONS: Record<StatusIconName, Component> = {
	activity: Activity,
	book: BookOpen,
	calendar: CalendarClock,
	database: Database,
	film: Clapperboard,
	globe: Globe,
	gauge: Gauge,
	branch: GitBranch,
	disk: HardDrive,
	heartbeat: HeartPulse,
	overdue: AlarmClock,
	queue: ListOrdered,
	stuck: Hourglass,
	failing: TriangleAlert,
	locked: Lock,
	music: Music,
	game: Gamepad2,
	guessed: UserSearch,
	network: Network,
	package: PackageCheck,
	pencil: Pencil,
	shield: ShieldCheck,
	server: Server,
	users: Users,
	wand: WandSparkles,
	wrench: Wrench
};

/** Each enrichment source's icon, by its check name in lower case: what it holds. */
const ENRICHMENT_SOURCES: Record<string, StatusIconName> = {
	musicbrainz: 'music',
	discogs: 'music',
	openlibrary: 'book',
	tmdb: 'film',
	tvmaze: 'film',
	igdb: 'game',
	wikidata: 'globe',
	viaf: 'users'
};

/** What a check with no recognised name gets; a known check must never land on it. */
export const FALLBACK_METRIC_ICON: StatusIconName = 'wrench';
/** What a group with no recognised name gets. */
export const FALLBACK_GROUP_ICON: StatusIconName = 'server';

/** `proxyInsecureOrigin` -> `Proxy Insecure Origin`. */
export function formatLabel(camel: string): string {
	return camel
		.replace(/([A-Z])/g, ' $1')
		.replace(/^./, (s) => s.toUpperCase())
		.replace(/\bCors\b/g, 'CORS')
		.replace(/^Tmdb$/, 'TMDB')
		.replace(/^Musicbrainz$/, 'MusicBrainz')
		.replace(/^Viaf$/, 'VIAF')
		.replace(/\bHttps?\b/g, (word) => word.toUpperCase());
}

export function formatGroup(key: string): string {
	if (key === 'sources') return 'Enrichment sources';
	return key.charAt(0).toUpperCase() + key.slice(1);
}

export function groupIconName(key: string): StatusIconName {
	if (key === 'database') return 'database';
	if (key === 'system') return 'activity';
	if (key === 'pool') return 'gauge';
	if (key === 'migration') return 'branch';
	if (key === 'configuration' || key === 'proxy') return 'network';
	if (key === 'storage') return 'disk';
	if (key === 'scheduler') return 'calendar';
	if (key === 'identity') return 'shield';
	// The wand an item's Enrich sources shows, so the group reads as enrichment.
	if (key === 'sources') return 'wand';
	return FALLBACK_GROUP_ICON;
}

export function metricIconName(label: string): StatusIconName {
	const lower = label.toLowerCase();
	// Before the database rule, which "tmdb" would otherwise match.
	if (lower in ENRICHMENT_SOURCES) return ENRICHMENT_SOURCES[lower];
	if (lower.includes('source')) return 'wand';
	if (lower.includes('proxy') || lower.includes('cors')) return 'network';
	if (lower.includes('database') || lower.includes('db')) return 'database';
	if (lower.includes('migration') || lower.includes('schema')) return 'branch';
	if (lower.includes('pool') || lower.includes('connection')) return 'gauge';
	if (lower.includes('storage') || lower.includes('space')) return 'disk';
	if (lower.includes('writable')) return 'pencil';
	if (lower.includes('version') || lower.includes('build')) return 'package';
	if (lower.includes('health') || lower.includes('status')) return 'shield';
	if (lower.includes('heartbeat')) return 'heartbeat';
	if (lower.includes('overdue')) return 'overdue';
	if (lower.includes('queue')) return 'queue';
	if (lower.includes('stuck')) return 'stuck';
	if (lower.includes('failing')) return 'failing';
	if (lower.includes('guessed')) return 'guessed';
	if (lower.includes('address')) return 'network';
	if (lower.includes('locked')) return 'locked';
	if (lower.includes('response')) return 'activity';
	return FALLBACK_METRIC_ICON;
}

export const groupIcon = (key: string): Component => ICONS[groupIconName(key)];
export const metricIcon = (label: string): Component => ICONS[metricIconName(label)];

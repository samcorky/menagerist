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
	History,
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
	| 'stale'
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
	stale: History,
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
	digikey: 'package',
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
		.replace(/^Digikey$/, 'DigiKey')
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
	if (lower.includes('storage') || lower.includes('space') || lower.includes('size')) {
		return 'disk';
	}
	if (lower.includes('writable')) return 'pencil';
	if (lower.includes('version') || lower.includes('build')) return 'package';
	if (lower.includes('health') || lower.includes('status')) return 'shield';
	if (lower.includes('heartbeat')) return 'heartbeat';
	if (lower.includes('overdue')) return 'overdue';
	if (lower.includes('queue')) return 'queue';
	if (lower.includes('stuck')) return 'stuck';
	if (lower.includes('failing') || lower.includes('warning')) return 'failing';
	if (lower.includes('stale')) return 'stale';
	if (lower.includes('guessed')) return 'guessed';
	if (lower.includes('address')) return 'network';
	if (lower.includes('locked')) return 'locked';
	if (lower.includes('response')) return 'activity';
	return FALLBACK_METRIC_ICON;
}

export const groupIcon = (key: string): Component => ICONS[groupIconName(key)];
export const metricIcon = (label: string): Component => ICONS[metricIconName(label)];

/** What each page a check can point at is called, in words that say what it is for. */
export const LINK_LABELS: Readonly<Record<string, string>> = {
	'/admin/scheduled-tasks': 'View scheduled tasks'
};
const LINK_FALLBACK = 'More information';

export interface StatusLink {
	label: string;
	/** An in-app path when `external` is false, otherwise the full address. */
	href: string;
	external: boolean;
}

/**
 * The link a warning or failure offers, from the draft's `links`: its `related` address.
 * Only http and https addresses become links, so a `javascript:` one can never be clicked. An
 * address on this app's own origin becomes an in-app path.
 */
export function relatedLink(
	links: Readonly<Record<string, string>> | null | undefined,
	origin: string
): StatusLink | null {
	const value = links?.related;
	if (!value) return null;
	let url: URL;
	try {
		url = new URL(value, origin);
	} catch {
		return null;
	}
	if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
	if (url.origin === origin) {
		return {
			label: LINK_LABELS[url.pathname] ?? LINK_FALLBACK,
			href: `${url.pathname}${url.search}${url.hash}`,
			external: false
		};
	}
	return { label: LINK_FALLBACK, href: url.href, external: true };
}

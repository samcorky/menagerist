import type { Component } from 'svelte';
import {
	Activity,
	ArrowLeftRight,
	Archive,
	Cable,
	Bookmark,
	CalendarClock,
	Compass,
	House,
	Info,
	Laptop,
	LayoutGrid,
	Library,
	MonitorSmartphone,
	PackageOpen,
	Settings2,
	Shield,
	SlidersHorizontal,
	Tag,
	Trash2,
	UserRound,
	Users,
	WandSparkles
} from '@lucide/svelte';
import type { Permission } from '$lib/auth';
import { displayMode } from '$lib/display-mode.svelte';
import { enrichmentSources } from '$lib/enrichment-sources.svelte';
import { sourcesWaiting } from '$lib/sources-waiting.svelte';

/** Whether the signed-in account holds a permission (`auth.can`). */
export type ManagePermissionCheck = (permission: Permission) => boolean;

export type ManageItem = {
	href: string;
	label: string;
	icon: Component;
	/** Shown only to accounts that hold this permission, like the Administration hub's cards. */
	permission?: Permission;
	/** The tile copy on a hub page. Sidebar rows show the label alone. */
	description?: string;
	/** Which hub page lists this entry as a tile. Sidebar-only entries leave it unset. */
	hub?: ManageHub;
	/** Left out while this is true, for an entry that stops making sense in some state. */
	hideWhen?: () => boolean;
	/** A count drawn beside the label; nothing is drawn while it is zero. */
	badge?: () => number;
};

/** The two hub pages that list entries as tiles: /settings and /admin. */
export type ManageHub = 'settings' | 'admin';

export type ManageGroup = { label: string; items: ManageItem[] };

/** The everyday destinations, shown above the groups in the app sidebar. */
export const mainDestinations: ManageItem[] = [
	{ href: '/', label: 'Home', icon: House },
	{ href: '/items', label: 'Items', icon: LayoutGrid },
	{ href: '/collections', label: 'Collections', icon: Library },
	{ href: '/explore', label: 'Explore', icon: Compass },
	// Searching outward at the sources (#990), only while one is turned on.
	{
		href: '/sources',
		label: 'Sources',
		icon: WandSparkles,
		hideWhen: () => !enrichmentSources.on,
		// What the person's runs left for them since they last opened the page listing it (#362).
		badge: () => sourcesWaiting.fresh
	}
];

/** The everyday destinations this person sees now: Sources goes while no source is on. */
export const visibleDestinations = (): ManageItem[] =>
	mainDestinations.filter((item) => !item.hideWhen?.());

const LIBRARY: ManageItem[] = [
	{
		href: '/library/item-types',
		label: 'Item types',
		icon: Tag,
		hub: 'settings',
		description: 'Organise your items with types like "Film", "Person", or "Event".'
	},
	{
		href: '/library/connection-types',
		label: 'Connection types',
		icon: ArrowLeftRight,
		hub: 'settings',
		description: 'Define how items connect - "Directed by", "Signed by", "Part of".'
	},
	{
		href: '/library/connections',
		label: 'Connections',
		icon: Cable,
		hub: 'settings',
		description: 'Every connection between your items, by type or by item.'
	},
	{
		href: '/library/saved-fields',
		label: 'Saved fields',
		icon: Bookmark,
		hub: 'settings',
		description: 'Reuse a field or a list of choices across item types.'
	},
	{
		href: '/library/examples',
		label: 'Examples',
		icon: PackageOpen,
		hub: 'settings',
		description: 'Explore Menagerist with ready-made example items.'
	},
	{
		href: '/library/recently-deleted',
		label: 'Recently deleted',
		icon: Trash2,
		hub: 'settings',
		description: 'Restore items and collections you deleted, or delete them for good.'
	}
];

const ACCOUNT: ManageItem[] = [
	{
		href: '/settings/account',
		label: 'Account',
		icon: UserRound,
		hub: 'settings',
		description: 'Change your password.'
	},
	{
		href: '/settings/preferences',
		label: 'Preferences',
		icon: Settings2,
		hub: 'settings',
		description: 'Choose how Menagerist works for you.'
	},
	{
		href: '/settings/install',
		label: 'Install the app',
		icon: MonitorSmartphone,
		hub: 'settings',
		description: 'Open Menagerist from your home screen or dock.',
		// Nothing to install once this is the installed app.
		hideWhen: () => displayMode.standalone
	}
];

const SYSTEM: ManageItem[] = [
	{
		href: '/status',
		label: 'Status',
		icon: Activity,
		hub: 'settings',
		description: 'Health checks, database connectivity and updates.'
	},
	{
		href: '/settings/about',
		label: 'About',
		icon: Info,
		hub: 'settings',
		description: 'Version, source code and credits.'
	},
	{
		href: '/admin/users',
		label: 'Users',
		icon: Users,
		permission: 'identity:user:list',
		hub: 'admin',
		description: 'Add people, change roles and reset passwords.'
	},
	{
		href: '/admin/devices',
		label: 'Devices',
		icon: Laptop,
		permission: 'identity:session:list',
		hub: 'admin',
		description: "See everyone's active devices and sign them out."
	},
	{
		href: '/admin/backups',
		label: 'Backups',
		icon: Archive,
		permission: 'backup:archive:read',
		hub: 'admin',
		description: 'Create, download and check complete instance backups.'
	},
	{
		href: '/admin/scheduled-tasks',
		label: 'Scheduled tasks',
		icon: CalendarClock,
		permission: 'scheduling:job:read',
		hub: 'admin',
		description: 'See what runs in the background and start a task now.'
	},
	{
		href: '/settings/server',
		label: 'Admin settings',
		icon: SlidersHorizontal,
		permission: 'settings:instance:read',
		hub: 'admin',
		description: 'Change schedules and how long things are kept.'
	}
];

/** The sidebar's sections, with admin entries left out for accounts without their permission. */
export function manageGroups(can: ManagePermissionCheck): ManageGroup[] {
	const visible = (items: ManageItem[]) =>
		items.filter((item) => (!item.permission || can(item.permission)) && !item.hideWhen?.());
	return [
		{ label: 'Library', items: LIBRARY },
		{ label: 'Account', items: visible(ACCOUNT) },
		{ label: 'System', items: visible(SYSTEM) }
	];
}

/**
 * Every place the app's navigation lists, for the page change to treat as peers: switching
 * between them is not a step in or out, so it fades rather than slides. Whatever the account may
 * see, since the address says where it goes, not who is going.
 */
export function navigationPeers(): ReadonlySet<string> {
	const entries = [...mainDestinations, ...manageGroups(() => true).flatMap((g) => g.items)];
	// The two hubs, and the bottom bar's New.
	return new Set([...entries.map((item) => item.href), '/settings', '/admin', '/items/new']);
}

/** The hub pages themselves, which list the entries below them rather than being one. */
const HUB_HREFS: Record<ManageHub, string> = { settings: '/settings', admin: '/admin' };

/** The single tile on /settings standing in for the whole Administration hub. */
const ADMIN_TILE: ManageItem = {
	href: '/admin',
	label: 'Administration',
	icon: Shield,
	description: 'Manage users, devices, backups, scheduled tasks and settings.'
};

/** Whether the account can reach any page on the Administration hub. */
export function canSeeAdmin(can: ManagePermissionCheck): boolean {
	return SYSTEM.some((item) => item.permission !== undefined && can(item.permission));
}

/**
 * A hub page's tiles, in sidebar order, left out for accounts without their permission. The
 * Administration hub is one tile on /settings rather than its five pages being repeated there.
 */
export function hubTiles(hub: ManageHub, can: ManagePermissionCheck): ManageItem[] {
	const tiles = manageGroups(can)
		.flatMap((group) => group.items)
		.filter((item) => item.hub === hub);
	return hub === 'settings' && canSeeAdmin(can) ? [...tiles, ADMIN_TILE] : tiles;
}

/** Whether a path belongs to the settings and administration area that gets the sidebar. */
export function isManageRoute(pathname: string): boolean {
	const hrefs = [
		...Object.values(HUB_HREFS),
		...[LIBRARY, ACCOUNT, SYSTEM].flat().map((i) => i.href)
	];
	return hrefs.some((href) => pathname === href || pathname.startsWith(`${href}/`));
}

/** The sidebar entry for the current path (also for pages below it); none on the hub pages. */
export function activeManageHref(pathname: string, can: ManagePermissionCheck): string | undefined {
	const sections = manageGroups(can).flatMap((group) => group.items);
	return [...mainDestinations, ...sections].find((item) =>
		item.href === '/'
			? pathname === '/'
			: pathname === item.href || pathname.startsWith(`${item.href}/`)
	)?.href;
}

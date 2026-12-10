<script lang="ts">
	import './layout.css';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { noteArrival, replaceNext } from '$lib/in-app-history.js';
	import {
		keepLayersThrough,
		popAllLayers,
		restoreLayers,
		takeStaysOnPage
	} from '$lib/back-layers.js';
	import { onNavigate, beforeNavigate, afterNavigate, goto } from '$app/navigation';
	import { CirclePlus, LayoutGrid, House, Settings, Library, Menu, Search } from '@lucide/svelte';
	import UnreachableIcon from '$lib/components/unreachable-icon.svelte';
	import { onMount, setContext, untrack } from 'svelte';
	import { Toaster, toast } from 'svelte-sonner';
	import { Button } from '$lib/components/ui/button/index.js';
	import { TooltipProvider } from '$lib/components/ui/tooltip/index.js';
	import AppSidebar from '$lib/components/app-sidebar.svelte';
	import { sidebar } from '$lib/sidebar.svelte';
	import { prefetchAllIcons } from '$lib/all-icons';
	import { isManageRoute, navigationPeers } from '$lib/manage-nav';
	import { isTextEntry } from '$lib/text-entry';
	import { MediaQuery } from 'svelte/reactivity';
	import { PAGE_ALIGN, type PageAlignSource } from '$lib/page-context';
	import { inlineSearch } from '$lib/viewport.svelte.js';
	import IconButton from '$lib/components/icon-button.svelte';
	import ThemeToggle from '$lib/components/theme-toggle.svelte';
	import UserMenu from '$lib/components/user-menu.svelte';
	import { accountMenuInTopBar } from '$lib/account-placement';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import { auth } from '$lib/auth.svelte.js';
	import { guardDecision } from '$lib/auth';
	import { animatesNavigation, navigationDirection, takeGoesUp } from '$lib/view-transition';
	import {
		changesPage,
		jumpsToFragment,
		restoreScroll,
		savePosition,
		savedPosition,
		scrollToFragment
	} from '$lib/scroll-restore';
	import {
		checkWhenShown,
		registerServiceWorker,
		resetIfAsked,
		workerSupported
	} from '$lib/service-worker-client';
	import { themeController } from '$lib/theme.svelte.js';
	import { offlineController, unreachableWording } from '$lib/offline.svelte.js';
	import { displayMode } from '$lib/display-mode.svelte.js';
	import { installPrompt } from '$lib/install-prompt.svelte.js';
	import BackToTop from '$lib/components/back-to-top.svelte';
	import OfflineBanner from '$lib/components/offline-banner.svelte';
	import { captureController } from '$lib/capture.svelte.js';
	import { searchPaletteController } from '$lib/search-palette.svelte.js';
	import SearchPalette from '$lib/components/search-palette.svelte';
	import CaptureSheet from '$lib/components/capture-sheet.svelte';
	import DeviceNameDialog from '$lib/components/device-name-dialog.svelte';
	import { registerShortcut, attachShortcuts } from '$lib/shortcuts.svelte';
	import ShortcutsHelpDialog from '$lib/components/shortcuts-help-dialog.svelte';
	import { shortcutsHelp } from '$lib/shortcuts-help.svelte';

	// On a phone the keyboard takes half the screen, so the bottom bar steps aside while a text
	// field has focus instead of riding above the keyboard.
	const touch = new MediaQuery('any-hover: none', false);
	let fieldFocused = $state(false);
	const keyboardUp = $derived(touch.current && fieldFocused);
	// The bar comes back a moment after focus leaves the field, not at once: it changes the page's
	// height, and doing that between pressing and lifting a finger on Save loses the tap.
	let restoreTimer: ReturnType<typeof setTimeout> | undefined;
	function trackFocus(event: FocusEvent) {
		clearTimeout(restoreTimer);
		if (event.type === 'focusin' && isTextEntry(event.target as HTMLElement | null)) {
			fieldFocused = true;
		} else {
			restoreTimer = setTimeout(() => (fieldFocused = false), 300);
		}
	}

	let { children } = $props();

	$effect(() => {
		themeController.init();
	});

	$effect(() => offlineController.init());

	$effect(() => displayMode.init());

	$effect(() => installPrompt.init());

	// Launched with no connection, the sign-in check fails: try again once the connection returns.
	$effect(() => {
		void offlineController.retryCount;
		untrack(() => {
			if (auth.loadFailed) void auth.init();
		});
	});

	$effect(() => {
		function suppressViewTransitionAbort(e: PromiseRejectionEvent) {
			if (e.reason instanceof DOMException && e.reason.name === 'InvalidStateError') {
				e.preventDefault();
			}
		}
		window.addEventListener('unhandledrejection', suppressViewTransitionAbort);
		return () => window.removeEventListener('unhandledrejection', suppressViewTransitionAbort);
	});

	// Read in the capture phase, so it is set before the router handles the same event.
	let browserAnimated = false;
	$effect(() => {
		const note = (event: PopStateEvent) => (browserAnimated = event.hasUAVisualTransition);
		window.addEventListener('popstate', note, true);
		return () => window.removeEventListener('popstate', note, true);
	});

	onNavigate((navigation) => {
		const goesUp = takeGoesUp();
		const { type, from, to } = navigation;
		if (!document.startViewTransition) return;
		if (!animatesNavigation({ type, from, to, browserAnimated })) return;
		// The CSS reads the direction to slide the pages the way the user travelled.
		const root = document.documentElement;
		root.dataset.navDirection = navigationDirection(navigation, navigationPeers(), goesUp);
		return new Promise((done) => {
			const transition = document.startViewTransition(async () => {
				done();
				await navigation.complete.catch(() => {});
			});
			void transition.finished.catch(() => {}).finally(() => delete root.dataset.navDirection);
		});
	});

	// Leaving the page from inside an open sheet (a link, a redirect) first closes it by going
	// back, then navigates: otherwise the sheet's history entry would stay between the two pages.
	// A navigation that stays on the page, such as filters written to the address, leaves the
	// sheet open and keeps its entry.
	beforeNavigate(({ cancel, to, type, willUnload }) => {
		const staysOnPage = takeStaysOnPage();
		if (!to || willUnload || type === 'popstate' || !(page.state.layers?.length ?? 0)) return;
		if (to.url.pathname === page.url.pathname || staysOnPage) {
			keepLayersThrough();
			return;
		}
		cancel();
		// The target is a URL the router already accepted.
		void popAllLayers().then(() =>
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			goto(to.url)
		);
	});

	// SvelteKit only manages window scroll; the app scrolls inside #main-scroll.
	let cancelRestore: (() => void) | undefined;
	beforeNavigate(({ from, type }) => {
		cancelRestore?.();
		const el = document.getElementById('main-scroll');
		if (el && from && type !== 'leave') savePosition(from.url, el.scrollTop);
	});
	afterNavigate(({ from, to, type, delta }) => {
		noteArrival({ type, from, to, delta });
		restoreLayers();
		const el = document.getElementById('main-scroll');
		if (!el || !to || type === 'enter') return;
		if (type === 'popstate') {
			const top = savedPosition(to.url);
			if (top !== undefined) cancelRestore = restoreScroll(el, top);
		} else if (jumpsToFragment(from?.url, to.url)) {
			scrollToFragment(el, to.url.hash);
		} else if (!to.url.hash && changesPage(from?.url, to.url)) {
			el.scrollTop = 0;
		}
	});

	onMount(() => {
		void auth.init();
		// For a person whose types use an icon outside the curated set: fetch the full set now, while
		// idle, so those icons are drawn at once on the first page that shows them (#885).
		prefetchAllIcons();
		if (!workerSupported()) return;
		let stopChecking: (() => void) | undefined;
		void (async () => {
			if (await resetIfAsked(new URL(location.href), (to) => location.replace(to))) return;
			const registration = await registerServiceWorker((apply) =>
				toast('A new version is ready', {
					id: 'app-update',
					description: "Reload when you've saved your work.",
					duration: Infinity,
					action: { label: 'Reload', onClick: apply }
				})
			);
			if (registration) stopChecking = checkWhenShown(registration);
		})();
		return () => stopChecking?.();
	});

	const pathname = $derived(page.url.pathname);
	const decision = $derived(
		guardDecision({
			pathname,
			search: page.url.search,
			hash: page.url.hash,
			setupRequired: auth.setupRequired,
			signedIn: auth.signedIn,
			passwordExpired: auth.passwordExpired,
			rememberPath: !auth.leftOnPurpose
		})
	);
	const showPage = $derived(auth.ready && decision.action === 'allow');
	// Navigation is only useful once signed in and free to use it.
	const showNav = $derived(auth.signedIn && !auth.passwordExpired);
	// The start screen when the sign-in check failed: the server unreachable (it is checked again in
	// the background), the browser offline, or an error the server answered with.
	const offlineWording = $derived(
		offlineController.offline
			? unreachableWording(offlineController.browserOffline)
			: { title: "Can't reach Menagerist", detail: 'Try again in a moment.' }
	);

	$effect(() => {
		if (auth.ready && decision.action === 'redirect') {
			replaceNext();
			// The guard builds same-origin paths; the app has no base path.
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			void goto(decision.to, { replaceState: true });
		}
	});

	// Pages sit against the sidebar when there is one, and centre on the signed-out screens.
	const pageAlign: PageAlignSource = {
		get current() {
			return showNav ? 'start' : 'center';
		}
	};
	setContext(PAGE_ALIGN, pageAlign);

	const homeActive = $derived(pathname === resolve('/'));
	const itemsActive = $derived(pathname.startsWith(resolve('/items')));
	const collectionsActive = $derived(pathname.startsWith(resolve('/collections')));
	const newActive = $derived(captureController.open);
	const searchActive = $derived(searchPaletteController.open);
	// Every page in the settings and administration area, from the one registry, so entries that
	// live outside /settings (Library, Status) still light the tab up.
	const settingsActive = $derived(isManageRoute(pathname));

	$effect(() => {
		return registerShortcut({
			id: 'global-quick-capture-mod-k',
			keys: '$mod+k',
			description: 'Quick capture',
			group: 'Add item',
			handler: (e) => {
				if (!showNav) return;
				e.preventDefault();
				captureController.show();
			}
		});
	});

	$effect(() => {
		return registerShortcut({
			id: 'global-quick-capture-n',
			keys: 'n',
			description: 'Quick capture',
			group: 'Add item',
			handler: () => showNav && captureController.show()
		});
	});

	$effect(() => {
		return registerShortcut({
			id: 'global-nav-collection',
			keys: 'g c',
			description: 'Go to Collection',
			group: 'Global',
			handler: () => goto(resolve('/items'))
		});
	});

	$effect(() => {
		return registerShortcut({
			id: 'global-nav-settings',
			keys: 'g s',
			description: 'Go to Settings',
			group: 'Global',
			handler: () => goto(resolve('/settings'))
		});
	});

	$effect(() => {
		return registerShortcut({
			id: 'global-nav-explore',
			keys: 'g e',
			description: 'Go to Explore',
			group: 'Global',
			handler: () => goto(resolve('/explore'))
		});
	});

	$effect(() => {
		return registerShortcut({
			id: 'global-help',
			keys: '[Shift]+?',
			description: 'Show keyboard shortcuts',
			group: 'Global',
			handler: () => shortcutsHelp.show()
		});
	});

	$effect(() => {
		return registerShortcut({
			id: 'global-search',
			keys: '[Shift]+/',
			description: 'Search',
			group: 'Search',
			handler: (e) => {
				if (!showNav) return;
				e.preventDefault();
				searchPaletteController.show();
			}
		});
	});

	$effect(() => attachShortcuts(window));
</script>

<svelte:window
	onresize={() => sidebar.setWidth(window.innerWidth)}
	onfocusin={trackFocus}
	onfocusout={trackFocus}
/>

<svelte:head>
	<link rel="icon" href="/favicon.svg" type="image/svg+xml" />
</svelte:head>

<Toaster richColors position="top-right" offset={{ top: '76px' }} mobileOffset={{ top: '68px' }} />
<CaptureSheet />
<DeviceNameDialog />
{#if !inlineSearch.current}
	<SearchPalette />
{/if}
<ShortcutsHelpDialog open={shortcutsHelp.open} onOpenChange={(v) => (shortcutsHelp.open = v)} />

<TooltipProvider>
	<!-- Fixed, not h-dvh: on Chrome for Android 100dvh can exceed the visible area, which lets the
	     whole document scroll and carries the bottom bar away. Only #main-scroll scrolls. -->
	<div
		class="fixed inset-0 flex flex-col"
		style="padding-left: env(safe-area-inset-left); padding-right: env(safe-area-inset-right)"
	>
		<header
			style="view-transition-name: site-header"
			class="sticky top-0 z-30 border-b bg-background/95 backdrop-blur"
		>
			<div class="flex items-center gap-2 px-3 py-1.5">
				{#if showNav}
					<IconButton
						label="Menu"
						labelOnTouch={false}
						aria-controls="app-sidebar"
						aria-expanded={sidebar.mode === 'drawer'
							? sidebar.drawerOpen
							: sidebar.mode === 'expanded'}
						onclick={() => sidebar.toggle()}
					>
						<Menu />
					</IconButton>
				{/if}
				<a
					href={resolve('/')}
					class="flex items-center gap-2 text-base font-semibold tracking-tight"
				>
					<span
						aria-hidden="true"
						class="size-6 shrink-0 bg-foreground"
						style="mask-image: url(/logo.svg); mask-size: contain; mask-repeat: no-repeat; mask-position: center; -webkit-mask-image: url(/logo.svg); -webkit-mask-size: contain; -webkit-mask-repeat: no-repeat; -webkit-mask-position: center;"
					></span>
					Menagerist
				</a>

				{#if showNav && inlineSearch.current}
					<div class="flex-1 px-2">
						<div class="mx-auto w-full max-w-xl">
							<SearchPalette inline />
						</div>
					</div>
				{:else}
					<div class="flex-1"></div>
				{/if}

				{#if showNav}
					{#if !inlineSearch.current}
						<IconButton
							label="Search"
							shortcut="/"
							labelOnTouch={false}
							class="max-md:hidden"
							onclick={() => searchPaletteController.show()}
						>
							<Search />
						</IconButton>
					{/if}
					<IconButton
						label="New item"
						shortcut="N"
						variant="default"
						class="max-md:hidden"
						onclick={() => goto(resolve('/items/new'))}
					>
						<CirclePlus />
					</IconButton>
				{/if}
				<ThemeToggle />
				{#if accountMenuInTopBar({ sidebarShown: showNav, mode: sidebar.mode })}
					<UserMenu />
				{/if}
			</div>
		</header>

		<div class="relative flex min-h-0 flex-1">
			{#if showNav}
				<AppSidebar />
			{/if}
			<div id="main-scroll" class="min-w-0 flex-1 overflow-x-hidden overflow-y-auto">
				{#if showPage}
					<OfflineBanner />
					{@render children()}
				{:else if auth.loadFailed}
					<main
						data-testid="start-offline"
						class="flex flex-1 flex-col items-center gap-3 px-4 py-16 text-center"
					>
						<UnreachableIcon class="size-10 text-muted-foreground/50" />
						<h1 class="font-heading text-xl font-semibold">
							{offlineWording.title}
						</h1>
						<p class="text-muted-foreground">{offlineWording.detail}</p>
						<Button class="pointer-coarse:h-11" onclick={() => auth.init()}>Try again</Button>
					</main>
				{:else}
					<div class="flex justify-center py-16">
						<Spinner class="size-6" />
					</div>
				{/if}
			</div>
			<BackToTop />
		</div>

		{#if showNav}
			<nav
				style="view-transition-name: site-nav; padding-bottom: calc(env(safe-area-inset-bottom) * 0.5)"
				class="shrink-0 border-t bg-background/95 backdrop-blur md:hidden {keyboardUp
					? 'h-0 overflow-hidden border-t-0 p-0 opacity-0'
					: ''}"
			>
				<div class="flex items-center px-0 py-1">
					<a
						href={resolve('/')}
						class="flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0 py-1.5 transition-colors {homeActive
							? 'text-foreground'
							: 'text-muted-foreground hover:text-foreground'}"
						aria-current={homeActive ? 'page' : undefined}
					>
						<House class="size-5" />
						<span class="max-w-full truncate text-[10px] font-medium tracking-tighter">Home</span>
					</a>

					<a
						href={resolve('/items')}
						class="flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0 py-1.5 transition-colors {itemsActive
							? 'text-foreground'
							: 'text-muted-foreground hover:text-foreground'}"
						aria-current={itemsActive ? 'page' : undefined}
					>
						<LayoutGrid class="size-5" />
						<span class="max-w-full truncate text-[10px] font-medium tracking-tighter">Items</span>
					</a>

					<a
						href={resolve('/collections')}
						class="flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0 py-1.5 transition-colors {collectionsActive
							? 'text-foreground'
							: 'text-muted-foreground hover:text-foreground'}"
						aria-current={collectionsActive ? 'page' : undefined}
					>
						<Library class="size-5" />
						<span class="max-w-full truncate text-[10px] font-medium tracking-tighter">
							Collections
						</span>
					</a>

					<button
						onclick={() => searchPaletteController.show()}
						aria-haspopup="dialog"
						aria-label="Search"
						class="flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0 py-1.5 transition-colors {searchActive
							? 'text-foreground'
							: 'text-muted-foreground hover:text-foreground'}"
					>
						<Search class="size-5" />
						<span class="max-w-full truncate text-[10px] font-medium tracking-tighter">Search</span>
					</button>

					<button
						onclick={() => captureController.show()}
						class="flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0 py-1.5 transition-colors {newActive
							? 'text-primary'
							: 'text-muted-foreground hover:text-foreground'}"
					>
						<CirclePlus class="size-5" />
						<span class="max-w-full truncate text-[10px] font-medium tracking-tighter">New</span>
					</button>

					<a
						href={resolve('/settings')}
						class="flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0 py-1.5 transition-colors {settingsActive
							? 'text-foreground'
							: 'text-muted-foreground hover:text-foreground'}"
						aria-current={settingsActive ? 'page' : undefined}
					>
						<Settings class="size-5" />
						<span class="max-w-full truncate text-[10px] font-medium tracking-tighter">
							Settings
						</span>
					</a>
				</div>
			</nav>
		{/if}
	</div>
</TooltipProvider>

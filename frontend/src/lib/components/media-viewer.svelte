<script lang="ts">
	import { Dialog } from 'bits-ui';
	import { cubicOut } from 'svelte/easing';
	import { fly } from 'svelte/transition';
	import { MediaQuery, SvelteMap } from 'svelte/reactivity';
	import {
		ChevronLeft,
		ChevronRight,
		Download,
		Info,
		Maximize,
		Minimize,
		Pencil,
		Star,
		Trash2,
		X,
		ZoomIn,
		ZoomOut
	} from '@lucide/svelte';
	import BackLayer from '$lib/components/back-layer.svelte';
	import PhotoLocation from '$lib/components/photo-location.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { formatDay } from '$lib/format-date';
	import type { NodeMediaItemResponse } from '$lib/api/client';
	import {
		clampPan,
		keyAction,
		pinchZoom,
		positionLabel,
		step,
		swipeAction,
		zoomIn,
		zoomOut,
		type Point
	} from '$lib/media-viewer';

	// A full-screen viewer for an item's pictures (#1208): move between them, zoom and pan, see
	// the details and act on the one shown. It is a dialog, so focus is held inside it, the page
	// behind does not scroll, Escape and the system Back gesture close it, and focus goes back to
	// what opened it. What the actions do is left to the gallery, which owns the rename and
	// delete dialogs and the calls.
	let {
		nodeId,
		edgeId,
		open = $bindable(false),
		items,
		index = $bindable(0),
		coverIds,
		oncover,
		ondownload,
		onrename,
		ondelete
	}: {
		/** The item the pictures are on, which a place can be set on. */
		nodeId?: string;
		/** The connection the pictures are on, which a place can be set on. */
		edgeId?: string;
		open?: boolean;
		items: readonly NodeMediaItemResponse[];
		index?: number;
		/** Ids of the pictures that are a cover. */
		coverIds: ReadonlySet<string>;
		oncover: (asset: NodeMediaItemResponse) => void;
		ondownload: (asset: NodeMediaItemResponse) => void;
		onrename: (asset: NodeMediaItemResponse) => void;
		ondelete: (asset: NodeMediaItemResponse) => void;
	} = $props();

	const current = $derived(items[index] ?? null);
	const isCover = $derived(current !== null && coverIds.has(current.id));

	let zoom = $state(1);
	let pan = $state<Point>({ x: 0, y: 0 });
	let dragging = $state(false);
	let fullLoaded = $state(false);
	let showDetails = $state(false);
	let fullscreen = $state(false);
	let content = $state<HTMLElement | null>(null);
	let stage = $state<HTMLElement | null>(null);
	let opener: HTMLElement | null = null;

	const canFullscreen = typeof document !== 'undefined' && document.fullscreenEnabled === true;

	// The picture shown is followed by its id, not its place in the list: the gallery reloads
	// and re-orders `items` when a cover is set, and the viewer must stay on the same picture.
	let shownId: string | null = null;

	// Which way the last move went, so the new picture eases in from that side.
	let direction = $state<1 | -1>(1);

	function go(to: number) {
		if (to === index) return;
		direction = to > index ? 1 : -1;
		index = to;
		shownId = items[to]?.id ?? null;
		zoom = 1;
		pan = { x: 0, y: 0 };
		fullLoaded = false;
	}

	// Keep the same picture in view as `items` changes. When it has gone (deleted), the next
	// one takes its place, or the one before when it was last, and none left closes the viewer.
	$effect(() => {
		if (!open) {
			shownId = null;
			return;
		}
		if (items.length === 0) {
			open = false;
			return;
		}
		const at = shownId === null ? -1 : items.findIndex((item) => item.id === shownId);
		if (at >= 0) {
			if (at !== index) index = at;
			return;
		}
		const keep = Math.min(Math.max(index, 0), items.length - 1);
		index = keep;
		shownId = items[keep].id;
		zoom = 1;
		pan = { x: 0, y: 0 };
		fullLoaded = false;
	});

	// Remember what opened the viewer so focus goes back to it, and open the details beside
	// the picture where there is room for them.
	$effect(() => {
		if (!open) return;
		opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		showDetails = window.matchMedia('(min-width: 1024px)').matches;
		fullLoaded = false;
		zoom = 1;
		pan = { x: 0, y: 0 };
	});

	function setZoom(next: number) {
		zoom = next;
		const box = stage?.getBoundingClientRect();
		pan = box ? clampPan(pan, next, { w: box.width, h: box.height }) : { x: 0, y: 0 };
	}

	function toggleFullscreen() {
		if (document.fullscreenElement) void document.exitFullscreen();
		else void content?.requestFullscreen?.();
	}

	function onKey(event: KeyboardEvent) {
		const action = keyAction(event);
		if (!action || !current) return;
		event.preventDefault();
		if (action === 'previous') go(step(index, items.length, -1));
		else if (action === 'next') go(step(index, items.length, 1));
		else if (action === 'zoomIn') setZoom(zoomIn(zoom));
		else if (action === 'zoomOut') setZoom(zoomOut(zoom));
		else if (action === 'fit') setZoom(1);
		else if (action === 'fullscreen' && canFullscreen) toggleFullscreen();
		else if (action === 'details') showDetails = !showDetails;
		else if (action === 'cover') oncover(current);
		else if (action === 'download') ondownload(current);
		else if (action === 'delete') ondelete(current);
	}

	// Pointers on the picture: one finger pans a zoomed picture or swipes between pictures at
	// fit, two fingers pinch.
	const pointers = new SvelteMap<number, Point>();
	let dragFrom: { at: Point; pan: Point } | null = null;
	let pinchFrom: { distance: number; zoom: number } | null = null;

	function distance() {
		const [a, b] = [...pointers.values()];
		return Math.hypot(a.x - b.x, a.y - b.y);
	}

	function down(event: PointerEvent) {
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
		pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		if (pointers.size === 2) {
			pinchFrom = { distance: distance(), zoom };
			dragFrom = null;
		} else {
			dragFrom = { at: { x: event.clientX, y: event.clientY }, pan };
			dragging = zoom > 1;
		}
	}

	function move(event: PointerEvent) {
		if (!pointers.has(event.pointerId)) return;
		pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		const box = stage?.getBoundingClientRect();
		if (!box) return;
		if (pointers.size === 2 && pinchFrom) {
			setZoom(pinchZoom(pinchFrom.zoom, pinchFrom.distance, distance()));
		} else if (dragFrom && zoom > 1) {
			pan = clampPan(
				{
					x: dragFrom.pan.x + event.clientX - dragFrom.at.x,
					y: dragFrom.pan.y + event.clientY - dragFrom.at.y
				},
				zoom,
				{ w: box.width, h: box.height }
			);
		}
	}

	function up(event: PointerEvent) {
		if (dragFrom && pointers.size === 1) {
			const swipe = swipeAction(event.clientX - dragFrom.at.x, event.clientY - dragFrom.at.y, zoom);
			if (swipe) go(step(index, items.length, swipe === 'next' ? 1 : -1));
		}
		pointers.delete(event.pointerId);
		if (pointers.size < 2) pinchFrom = null;
		if (pointers.size === 0) {
			dragFrom = null;
			dragging = false;
		}
	}

	function wheel(event: WheelEvent) {
		// A trackpad pinch arrives as a wheel with Ctrl held; a plain scroll is left alone.
		if (!event.ctrlKey) return;
		event.preventDefault();
		setZoom(event.deltaY < 0 ? zoomIn(zoom) : zoomOut(zoom));
	}

	function formatSize(bytes: number) {
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
		return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
	}

	// Motion follows the guide's times (§22): the panel 220 ms, a picture 180 ms. Reduced motion
	// moves nothing: the things are simply there.
	const reduced = new MediaQuery('(prefers-reduced-motion: reduce)');
	const wide = new MediaQuery('(min-width: 1024px)');
	const panelFly = $derived(
		reduced.current
			? { duration: 0 }
			: wide.current
				? { x: 320, duration: 220, easing: cubicOut }
				: { y: 240, duration: 220, easing: cubicOut }
	);
	const pictureFly = $derived(
		reduced.current ? { duration: 0 } : { x: 28 * direction, duration: 180, easing: cubicOut }
	);

	const iconButton =
		'text-white hover:bg-white/10 hover:text-white focus-visible:ring-white/40 pointer-coarse:size-11';
</script>

<svelte:document onfullscreenchange={() => (fullscreen = document.fullscreenElement !== null)} />

<Dialog.Root bind:open>
	{#if open}
		<BackLayer onclose={() => (open = false)} />
	{/if}
	<Dialog.Portal>
		<Dialog.Overlay
			class="fixed inset-0 z-50 bg-black/95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0 motion-reduce:animate-none"
		/>
		<Dialog.Content
			bind:ref={content}
			data-testid="media-viewer"
			class="fixed inset-0 z-50 flex flex-col bg-black text-white duration-200 outline-none data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.985] motion-reduce:animate-none"
			onkeydown={onKey}
			onCloseAutoFocus={(event) => {
				event.preventDefault();
				opener?.focus();
			}}
		>
			<Dialog.Title class="sr-only">Pictures</Dialog.Title>
			<Dialog.Description class="sr-only">
				Use the arrow keys or swipe to move between pictures.
			</Dialog.Description>

			<div class="flex h-14 shrink-0 items-center gap-2 border-b border-white/15 px-2 sm:px-4">
				<Dialog.Close>
					{#snippet child({ props })}
						<Button
							{...props}
							variant="ghost"
							size="icon"
							class={iconButton}
							aria-label="Close viewer"
							title="Close (Escape)"
						>
							<X />
						</Button>
					{/snippet}
				</Dialog.Close>
				<div class="min-w-0 flex-1">
					<div class="truncate font-medium" data-testid="viewer-name">{current?.filename}</div>
					<div class="text-xs text-white/70" data-testid="viewer-position">
						{positionLabel(index, items.length)}
					</div>
				</div>
				<div class="hidden items-center gap-1 sm:flex">
					<Button
						variant="ghost"
						size="icon"
						class={iconButton}
						aria-label="Zoom out"
						title="Zoom out (-)"
						disabled={zoom <= 1}
						onclick={() => setZoom(zoomOut(zoom))}
					>
						<ZoomOut />
					</Button>
					<span class="min-w-12 text-center text-xs text-white/70" data-testid="viewer-zoom">
						{zoom === 1 ? 'Fit' : `${Math.round(zoom * 100)}%`}
					</span>
					<Button
						variant="ghost"
						size="icon"
						class={iconButton}
						aria-label="Zoom in"
						title="Zoom in (+)"
						onclick={() => setZoom(zoomIn(zoom))}
					>
						<ZoomIn />
					</Button>
					<span class="mx-1 h-5 w-px bg-white/20"></span>
					<Button
						variant="ghost"
						size="icon"
						class={iconButton}
						aria-label={isCover ? 'Remove as cover' : 'Set as cover'}
						aria-pressed={isCover}
						title="Cover (C)"
						onclick={() => current && oncover(current)}
					>
						<Star class={isCover ? 'fill-current' : ''} />
					</Button>
					<Button
						variant="ghost"
						size="icon"
						class={iconButton}
						aria-label="Download"
						title="Download (D)"
						onclick={() => current && ondownload(current)}
					>
						<Download />
					</Button>
					<Button
						variant="ghost"
						size="icon"
						class={[iconButton, showDetails && 'bg-white/15']}
						aria-label="Details"
						aria-pressed={showDetails}
						title="Details (I)"
						onclick={() => (showDetails = !showDetails)}
					>
						<Info />
					</Button>
					{#if canFullscreen}
						<Button
							variant="ghost"
							size="icon"
							class={iconButton}
							aria-label={fullscreen ? 'Leave full screen' : 'Full screen'}
							title="Full screen (F)"
							onclick={toggleFullscreen}
						>
							{#if fullscreen}<Minimize />{:else}<Maximize />{/if}
						</Button>
					{/if}
				</div>
			</div>

			<div class="relative flex min-h-0 flex-1">
				<div
					bind:this={stage}
					role="presentation"
					data-testid="viewer-stage"
					class="relative flex min-w-0 flex-1 touch-none items-center justify-center overflow-hidden select-none {zoom >
					1
						? dragging
							? 'cursor-grabbing'
							: 'cursor-grab'
						: ''}"
					onpointerdown={down}
					onpointermove={move}
					onpointerup={up}
					onpointercancel={up}
					onwheel={wheel}
					ondblclick={() => setZoom(zoom > 1 ? 1 : 2)}
				>
					{#key current?.id}
						{#if current}
							<div
								class="absolute inset-0 grid"
								data-testid="viewer-picture"
								in:fly|global={pictureFly}
								style="transform: translate({pan.x}px, {pan.y}px) scale({zoom}); transition: {dragging
									? 'none'
									: 'transform 150ms'};"
							>
								{#if current.thumbnail_url && current.content_url !== current.thumbnail_url}
									<img
										src={current.thumbnail_url}
										alt=""
										draggable="false"
										data-testid="viewer-thumb"
										class="col-start-1 row-start-1 size-full object-contain"
										aria-hidden="true"
									/>
								{/if}
								<img
									src={current.content_url}
									alt={current.filename}
									draggable="false"
									data-testid="viewer-image"
									{@attach (img) => {
										if (img.complete && img.naturalWidth > 0) fullLoaded = true;
									}}
									class="col-start-1 row-start-1 size-full object-contain transition-opacity duration-150 motion-reduce:transition-none {fullLoaded ||
									!current.thumbnail_url
										? 'opacity-100'
										: 'opacity-0'}"
									onload={() => (fullLoaded = true)}
								/>
							</div>
						{/if}
					{/key}
					{#if index > 0}
						<Button
							variant="ghost"
							size="icon"
							class="absolute top-1/2 left-2 -translate-y-1/2 rounded-full bg-white/10 text-white hover:bg-white/20 hover:text-white pointer-coarse:size-11"
							aria-label="Previous picture"
							title="Previous (Left arrow)"
							onpointerdown={(event) => event.stopPropagation()}
							onclick={() => go(step(index, items.length, -1))}
						>
							<ChevronLeft />
						</Button>
					{/if}
					{#if index < items.length - 1}
						<Button
							variant="ghost"
							size="icon"
							class="absolute top-1/2 right-2 -translate-y-1/2 rounded-full bg-white/10 text-white hover:bg-white/20 hover:text-white pointer-coarse:size-11"
							aria-label="Next picture"
							title="Next (Right arrow)"
							onpointerdown={(event) => event.stopPropagation()}
							onclick={() => go(step(index, items.length, 1))}
						>
							<ChevronRight />
						</Button>
					{/if}
				</div>

				{#if showDetails && current}
					<aside
						aria-label="Details"
						data-testid="viewer-details"
						transition:fly={panelFly}
						class="absolute inset-x-0 bottom-0 z-10 max-h-[60%] space-y-4 overflow-y-auto border-t border-white/15 bg-black/95 p-4 lg:static lg:max-h-none lg:w-80 lg:shrink-0 lg:border-t-0 lg:border-l"
					>
						<h2 class="text-sm font-semibold">Details</h2>
						<dl class="grid grid-cols-[6rem_1fr] gap-y-2 text-sm">
							<dt class="text-white/70">Name</dt>
							<dd class="min-w-0 break-words">{current.filename}</dd>
							<dt class="text-white/70">Size</dt>
							<dd>{formatSize(current.size)}</dd>
							<dt class="text-white/70">Type</dt>
							<dd>{current.content_type}</dd>
							<dt class="text-white/70">Added</dt>
							<dd>{formatDay(current.created_at)}</dd>
							<dt class="text-white/70">Cover</dt>
							<dd>{isCover ? 'This is the cover' : 'Not the cover'}</dd>
						</dl>
						{#if nodeId}
							<PhotoLocation assetId={current.id} itemId={nodeId} />
						{:else if edgeId}
							<PhotoLocation assetId={current.id} itemId={edgeId} on="edge" />
						{/if}
						<div class="flex flex-col gap-2">
							<Button
								variant="secondary"
								class="bg-white text-black hover:bg-white/90"
								onclick={() => oncover(current)}
							>
								{isCover ? 'Remove as cover' : 'Set as cover'}
							</Button>
							<Button
								variant="outline"
								class="border-white/30 bg-transparent text-white hover:bg-white/10 hover:text-white"
								onclick={() => onrename(current)}
							>
								<Pencil /> Rename
							</Button>
							<Button
								variant="outline"
								class="border-red-400/40 bg-transparent text-red-300 hover:bg-red-500/15 hover:text-red-200"
								onclick={() => ondelete(current)}
							>
								<Trash2 /> Delete
							</Button>
						</div>
					</aside>
				{/if}
			</div>

			<div
				class="hidden h-[88px] shrink-0 items-center justify-center gap-2 overflow-x-auto border-t border-white/15 px-4 sm:flex"
			>
				{#each items as item, position (item.id)}
					<button
						type="button"
						class="size-16 shrink-0 overflow-hidden rounded-md border-2 bg-white/10 outline-none focus-visible:ring-2 focus-visible:ring-white/60 {position ===
						index
							? 'border-white'
							: 'border-transparent opacity-80 hover:opacity-100'}"
						aria-label="Picture {position + 1} of {items.length}"
						aria-current={position === index ? 'true' : undefined}
						onclick={() => go(position)}
					>
						<img
							src={item.thumbnail_url ?? item.content_url}
							alt=""
							loading="lazy"
							class="size-full object-cover"
						/>
					</button>
				{/each}
			</div>

			<div
				class="grid shrink-0 grid-cols-4 border-t border-white/15 px-2 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))] sm:hidden"
			>
				<button
					type="button"
					class="flex min-h-14 flex-col items-center justify-center gap-1 text-xs"
					aria-pressed={isCover}
					onclick={() => current && oncover(current)}
				>
					<Star class="size-5 {isCover ? 'fill-current' : ''}" />
					Cover
				</button>
				<button
					type="button"
					class="flex min-h-14 flex-col items-center justify-center gap-1 text-xs"
					onclick={() => current && ondownload(current)}
				>
					<Download class="size-5" />
					Download
				</button>
				<button
					type="button"
					class="flex min-h-14 flex-col items-center justify-center gap-1 text-xs"
					aria-pressed={showDetails}
					onclick={() => (showDetails = !showDetails)}
				>
					<Info class="size-5" />
					Details
				</button>
				<button
					type="button"
					class="flex min-h-14 flex-col items-center justify-center gap-1 text-xs text-red-300"
					onclick={() => current && ondelete(current)}
				>
					<Trash2 class="size-5" />
					Delete
				</button>
			</div>
		</Dialog.Content>
	</Dialog.Portal>
</Dialog.Root>

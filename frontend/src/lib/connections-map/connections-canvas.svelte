<script lang="ts">
	import { onMount, untrack, type Snippet } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { Maximize, Minus, Plus } from '@lucide/svelte';
	import { select, type Selection } from 'd3-selection';
	import { zoom as d3zoom, zoomIdentity, type D3ZoomEvent, type ZoomBehavior } from 'd3-zoom';
	import type { Simulation } from 'd3-force';
	import IconButton from '$lib/components/icon-button.svelte';
	import { colourClasses, TYPE_COLOUR_KEYS } from '$lib/type-appearance';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { SOLID } from './controls';
	import type { Display } from './display';
	import { drawMap, type Paint } from './draw';
	import {
		boxOf,
		dotAt,
		fitView,
		isSettled,
		layoutOf,
		MAX_ZOOM,
		MIN_ZOOM,
		shadeFor,
		startingHeat,
		stepFor,
		viewOf,
		type Dot,
		type Graph,
		type Line,
		type View
	} from './graph';
	import { iconPath } from './icon-path';

	// Draws the connections map and lets it be panned, zoomed and pulled about. It is a picture: what
	// it shows is said in words by the page around it.
	let {
		graph,
		display,
		colourOf,
		iconOf,
		directional,
		label,
		selected = null,
		nameOf,
		onselect,
		class: className = '',
		children
	}: {
		graph: Graph;
		display: Display;
		/** The type colour (a key of the palette) an item is drawn in. */
		colourOf: (dot: Dot) => string;
		/** The name of an item's icon, or an empty string for the usual one. */
		iconOf: (dot: Dot) => string;
		/** Whether a connection type means something different the other way round. */
		directional: (type: string) => boolean;
		/** What the picture shows, for someone who cannot see it. */
		label: string;
		/** The item picked out, with its neighbours. */
		selected?: string | null;
		/** What to call a line, read from the item with this id. */
		nameOf: (line: Line, from: string) => string;
		onselect: (id: string | null) => void;
		class?: string;
		/** Laid over the picture, such as its options and a card for the item picked. */
		children?: Snippet;
	} = $props();

	// The layout may take this much of each frame, which leaves the page time to answer.
	const FRAME_MS = 10;
	// How far a press may stray, in pixels, and still be a tap.
	const TAP_SLACK = 5;
	// With reduced motion it settles before it is shown, unless that would hold the page up.
	const SETTLE_MS = 1500;
	// The card's width and half a name.
	const CLEAR_OF_CARD = 400;

	let host = $state<HTMLDivElement>();
	let canvas = $state<HTMLCanvasElement>();
	let swatches = $state<HTMLDivElement>();
	let size = { width: 0, height: 0, ratio: 1 };
	let view: View = { k: 1, x: 0, y: 0 };
	let paint: Paint | null = null;
	let layout: Simulation<Dot, Line> | null = null;
	let frame = 0;
	// Follow the layout as it spreads, until the person moves the map themselves.
	let following = true;
	// The item found by name, kept in view until the person moves the map or it is drawn anew.
	let centred: string | null = null;
	let dragged: { dot: Dot; pointer: number } | null = null;
	let grabbing = $state(false);
	// The dot a mouse is over, which is picked out while nothing is selected.
	let hovered = $state<string | null>(null);
	const focused = $derived(selected ?? hovered);
	// Where a press began, to tell a tap from a pull.
	let pressed: { x: number; y: number; dot: Dot | null } | null = null;
	let pulled = false;
	let zooming: ZoomBehavior<HTMLCanvasElement, unknown> | null = null;
	let surface: Selection<HTMLCanvasElement, unknown, null, undefined> | null = null;
	const reduced = new MediaQuery('(prefers-reduced-motion: reduce)');
	// Each icon in use is drawn once by the page, hidden, and its lines are read from there.
	const icons = $derived(display.icons ? [...new Set(graph.dots.map(iconOf))] : []);
	let iconBox = $state<HTMLDivElement>();
	let iconPaths: Record<string, Path2D> = {};
	let drawnAt = 0;

	function readIcons() {
		if (!iconBox) return;
		iconPaths = Object.fromEntries(
			[...iconBox.querySelectorAll<HTMLElement>('[data-icon]')].flatMap((element) => {
				const svg = element.querySelector('svg');
				return svg ? [[element.dataset.icon ?? '', iconPath(svg)]] : [];
			})
		);
		redraw();
	}

	function readPaint(): Paint | null {
		if (!swatches || !host) return null;
		const colour = (name: string) =>
			getComputedStyle(swatches!.querySelector(`[data-paint="${name}"]`)!).color;
		return {
			line: colour('line'),
			text: colour('text'),
			halo: colour('halo'),
			ring: colour('ring'),
			dots: Object.fromEntries(TYPE_COLOUR_KEYS.map((key) => [key, colour(key)])),
			font: getComputedStyle(host).fontFamily
		};
	}

	function redraw() {
		if (!frame) frame = requestAnimationFrame(step);
	}

	function step() {
		frame = 0;
		const moving = layout !== null && (dragged !== null || !isSettled(layout));
		if (layout && moving) {
			stepFor(layout, FRAME_MS);
			keepUp();
		}
		let fading = false;
		const context = canvas?.getContext('2d');
		if (context && paint) {
			// The item may have gone from the map while the mouse was still over it.
			const id = focused !== null && graph.neighbours.has(focused) ? focused : null;
			// After a rest the first frame counts as one, not as all the time since.
			const now = performance.now();
			const passed = reduced.current ? Infinity : Math.min(32, now - drawnAt);
			drawnAt = now;
			fading = shadeFor(graph, id, passed);
			drawMap(
				context,
				size,
				graph,
				view,
				paint,
				{ display, colourOf, directional, iconOf: (dot) => iconPaths[iconOf(dot)] },
				id === null ? null : { id, nameOf: (line) => nameOf(line, id) }
			);
		}
		if (moving || fading) redraw();
	}

	/** Move the map without it counting as the person's doing. */
	function show(next: View) {
		if (!surface || !zooming) return;
		surface.call(zooming.transform, zoomIdentity.translate(next.x, next.y).scale(next.k));
	}

	function fit() {
		show(fitView(boxOf(graph.dots), size.width, size.height));
	}

	/** Move the view along with the layout. */
	function keepUp() {
		if (following) fit();
		else if (centred !== null) centre(centred);
	}

	function letBe() {
		following = false;
		centred = null;
	}

	function showAll() {
		following = true;
		centred = null;
		fit();
		redraw();
	}

	function zoomBy(factor: number) {
		if (!surface || !zooming) return;
		letBe();
		surface.call(zooming.scaleBy, factor);
	}

	/** Bring an item to the middle, such as one just found by name. */
	export function centreOn(id: string) {
		following = false;
		centred = id;
		centre(id);
		redraw();
	}

	function centre(id: string) {
		const dot = graph.dots.find((d) => d.id === id);
		if (!dot || !host) return;
		// The middle of what its card leaves clear: the upper half of a narrow map (40rem, as in
		// item-card.svelte), or to the right of the card where the middle is too close to it.
		const narrow = host.clientWidth < 640;
		const width = narrow ? size.width : Math.max(size.width, 2 * CLEAR_OF_CARD);
		show(viewOf(dot, view, width, narrow ? size.height / 2 : size.height));
	}

	function pointAt(event: PointerEvent | MouseEvent | Touch) {
		const box = canvas!.getBoundingClientRect();
		return { x: event.clientX - box.left, y: event.clientY - box.top };
	}

	function dotUnder(event: PointerEvent | MouseEvent | Touch, finger: boolean): Dot | null {
		const { x, y } = pointAt(event);
		return dotAt(graph.dots, view, x, y, finger ? 14 : 4);
	}

	function pointerdown(event: PointerEvent) {
		// A second finger means a pinch, not a pull or a tap.
		if (!event.isPrimary) {
			pulled = true;
			return letGo();
		}
		if (event.button !== 0) return;
		const dot = dotUnder(event, event.pointerType !== 'mouse');
		pressed = { ...pointAt(event), dot };
		pulled = false;
		if (!dot) return;
		canvas!.setPointerCapture(event.pointerId);
		dragged = { dot, pointer: event.pointerId };
		grabbing = true;
	}

	function pointermove(event: PointerEvent) {
		const { x, y } = pointAt(event);
		// A finger is never quite still, so a small movement is still a tap.
		if (pressed && event.buttons && Math.hypot(x - pressed.x, y - pressed.y) >= TAP_SLACK) {
			pulled = true;
		}
		if (dragged?.pointer !== event.pointerId) {
			if (event.pointerType === 'mouse') hovered = dotUnder(event, false)?.id ?? null;
			return;
		}
		if (!pulled) return;
		dragged.dot.fx = (x - view.x) / view.k;
		dragged.dot.fy = (y - view.y) / view.k;
		letBe();
		layout?.alphaTarget(0.2);
		if (layout && layout.alpha() < 0.2) layout.alpha(0.2);
		redraw();
	}

	function pointerup(event: PointerEvent) {
		if (dragged?.pointer === event.pointerId) letGo();
	}

	function letGo() {
		if (!dragged) return;
		dragged.dot.fx = dragged.dot.fy = null;
		layout?.alphaTarget(0);
		dragged = null;
		grabbing = false;
		redraw();
	}

	/** Picks what was pressed, which may have moved on since. */
	function click() {
		if (!pulled) onselect(pressed?.dot?.id ?? null);
	}

	onMount(() => {
		const element = canvas!;
		zooming = d3zoom<HTMLCanvasElement, unknown>()
			.scaleExtent([MIN_ZOOM, MAX_ZOOM])
			.clickDistance(TAP_SLACK)
			// A press on a dot pulls the dot; anywhere else moves the map. A wheel or a pinch zooms.
			.filter((event: MouseEvent | TouchEvent | WheelEvent) => {
				if (event.type === 'wheel') return true;
				if ('touches' in event && event.touches.length > 1) return true;
				// The pointer event comes first, so a dot being pulled is known by now.
				return dragged === null && (!('button' in event) || event.button === 0);
			})
			.on('zoom', (event: D3ZoomEvent<HTMLCanvasElement, unknown>) => {
				view = { k: event.transform.k, x: event.transform.x, y: event.transform.y };
				if (event.sourceEvent) letBe();
				redraw();
			});
		surface = select(element);
		surface.call(zooming).on('dblclick.zoom', null);

		const resized = new ResizeObserver(() => {
			const { width, height } = host!.getBoundingClientRect();
			// Hidden behind the list: it is as it was when it comes back.
			if (width === 0) return;
			const ratio = window.devicePixelRatio || 1;
			const was = size;
			size = { width, height, ratio };
			element.width = Math.round(width * ratio);
			element.height = Math.round(height * ratio);
			if (following || centred !== null) keepUp();
			// What was in the middle stays there, such as when a phone is turned.
			else {
				const { k, x, y } = view;
				show({ k, x: x + (width - was.width) / 2, y: y + (height - was.height) / 2 });
			}
			redraw();
		});
		resized.observe(host!);
		paint = readPaint();
		// The theme is a class on the page; its colours change with it.
		const themed = new MutationObserver(() => {
			paint = readPaint();
			redraw();
		});
		themed.observe(document.documentElement, { attributeFilter: ['class'] });
		return () => {
			resized.disconnect();
			themed.disconnect();
			cancelAnimationFrame(frame);
			layout?.stop();
			surface?.on('.zoom', null);
		};
	});

	/** Lay the map out from where everything is now. */
	function layOut(fresh: number) {
		const next = layoutOf(graph, startingHeat(fresh, layout?.alpha() ?? 0), display);
		layout?.stop();
		layout = next;
		if (reduced.current) stepFor(next, SETTLE_MS);
		keepUp();
		redraw();
	}

	// Only these move anything; the rest is a matter of drawing it again.
	const shape = $derived([display.size, display.spacing, display.bySize, display.icons].join(' '));
	let shaped = '';
	$effect(() => {
		if (shape === shaped) return;
		const first = shaped === '';
		shaped = shape;
		if (!first) untrack(() => layOut(0));
	});

	$effect(() => {
		void graph;
		untrack(() => {
			dragged = null;
			grabbing = false;
			hovered = null;
			following = true;
			centred = null;
			// What is new comes in as the item still picked out has it, instead of fading there.
			if (selected !== null) shadeFor(graph, selected, Infinity);
			layOut(graph.fresh);
		});
	});

	$effect(() => {
		void colourOf;
		void directional;
		void focused;
		void nameOf;
		void display;
		redraw();
	});

	// Again when one arrives later, as an icon outside the usual set does.
	$effect(() => {
		void icons;
		if (!iconBox) return;
		readIcons();
		const watch = new MutationObserver(readIcons);
		watch.observe(iconBox, { childList: true, subtree: true });
		return () => watch.disconnect();
	});
</script>

<div
	bind:this={host}
	class={['@container relative overflow-hidden rounded-xl border bg-card', className]}
>
	<p class="sr-only">{label}</p>
	<canvas
		bind:this={canvas}
		data-testid="connections-canvas"
		aria-hidden="true"
		class={[
			'absolute inset-0 size-full touch-none',
			grabbing ? 'cursor-grabbing' : hovered ? 'cursor-pointer' : 'cursor-grab'
		]}
		onpointerdown={pointerdown}
		onpointermove={pointermove}
		onpointerup={pointerup}
		onpointercancel={pointerup}
		onpointerleave={() => (hovered = null)}
		onclick={click}
	></canvas>
	<!-- Under the page's own controls, clear of its Back to top button in the bottom corner. No
	     words on touch either: they would cover the picture. -->
	<div class="absolute top-13 right-2 z-10 flex flex-col gap-1.5 pointer-coarse:top-15">
		{#each [{ label: 'Zoom in', icon: Plus, act: () => zoomBy(1.4) }, { label: 'Zoom out', icon: Minus, act: () => zoomBy(1 / 1.4) }, { label: 'Show everything', icon: Maximize, act: showAll }] as control (control.label)}
			<IconButton
				label={control.label}
				labelOnTouch={false}
				variant="outline"
				class={SOLID}
				onclick={control.act}
			>
				<control.icon aria-hidden="true" />
			</IconButton>
		{/each}
	</div>
	{@render children?.()}
	<div bind:this={iconBox} class="hidden" aria-hidden="true">
		{#each icons as icon (icon)}<TypeIcon {icon} />{/each}
	</div>
	<!-- Read for their colours, so the picture uses the page's own and follows its theme. -->
	<div bind:this={swatches} class="hidden" aria-hidden="true">
		<span data-paint="line" class="text-muted-foreground/50"></span>
		<span data-paint="text" class="text-foreground"></span>
		<span data-paint="halo" class="text-card"></span>
		<span data-paint="ring" class="text-foreground"></span>
		{#each TYPE_COLOUR_KEYS as key (key)}
			<span data-paint={key} class={colourClasses(key).text}></span>
		{/each}
	</div>
</div>

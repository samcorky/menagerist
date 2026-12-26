<script lang="ts">
	import { untrack, type Snippet } from 'svelte';
	import { listNodeMedia, type EnrichmentProviderResponse } from '$lib/api/client';
	import { holdShape, rememberShape } from '$lib/cover-shape';
	import { enrichmentProviders } from '$lib/provider-labels';
	import { sourceLabel } from '$lib/source-pictures';
	import { COVER_SIZES, largestThumbnail, thumbnailSrcset } from '$lib/thumbnail-sizes';
	import { Skeleton } from '$lib/components/ui/skeleton/index.js';

	let {
		nodeId,
		class: cls = '',
		hiRes = false,
		thumbnailUrl,
		listSrcset,
		listSizes,
		sourcePicture = null,
		preview = null,
		previewSource = null,
		fit = false,
		children
	}: {
		nodeId: string;
		class?: string;
		hiRes?: boolean;
		/**
		 * The cover thumbnail a list or search already returned: a URL, or null for an item with no
		 * cover. Leave it out where the cover is not known, and the item's media is asked for instead.
		 */
		thumbnailUrl?: string | null;
		/**
		 * `srcset` and `sizes` for that thumbnail, when the list also returned larger ones, so a sharp
		 * screen fetches more pixels. Left out, the one thumbnail is used.
		 */
		listSrcset?: string;
		listSizes?: string;
		/**
		 * For an item with no cover, the picture a source it is matched to offers. It is shown live,
		 * not kept, and marked with its source so it is not taken for the person's own photo.
		 */
		sourcePicture?: { provider: string; url: string } | null;
		/**
		 * The cover thumbnail the person has already seen (on the card they opened this from). With
		 * `hiRes` it stays on screen while the item's media is read and the full picture loads, and
		 * the full picture fades in over it, so nothing is replaced on the way.
		 */
		preview?: string | null;
		/**
		 * For an item with no cover of its own, the source picture the card the person opened this
		 * from showed. It stays on screen while the item's media is read, in the shape the page then
		 * gives it, so the picture is not replaced by a loading state on the way.
		 */
		previewSource?: string | null;
		/** Show a card-sized picture whole inside its space, not cropped to fill it (#1214). */
		fit?: boolean;
		children?: Snippet;
	} = $props();

	const mediaPromise = $derived(
		thumbnailUrl !== undefined
			? null
			: listNodeMedia({ path: { node_id: nodeId } }).then(({ data }) => {
					const cover = data?.find((item) => item.attribute_key === 'cover');
					if (!cover) return null;
					return {
						thumb: cover.thumbnail_url ?? cover.content_url ?? null,
						// Where the thumbnails of several sizes are kept, the page shows one of those and
						// leaves the original, which can be many times larger, to the viewer.
						full:
							(cover.thumbnail_sizes.length > 0 ? largestThumbnail(cover) : cover.content_url) ??
							cover.thumbnail_url ??
							null,
						srcset: thumbnailSrcset(cover),
						// The thumbnail's size gives the picture's shape before any of it loads.
						width: cover.thumbnail_width ?? undefined,
						height: cover.thumbnail_height ?? undefined,
						// A cover kept from a source says which, so it is not taken for a photo.
						source: cover.source_provider ?? null
					};
				})
	);

	let thumbLoaded = $state(false);
	let fullLoaded = $state(false);
	// A source's picture that cannot be served (an author with no photo) gives way to the icon.
	let sourceFailed = $state(false);
	let providers = $state<EnrichmentProviderResponse[]>([]);

	$effect(() => {
		if (hiRes || sourcePicture) void enrichmentProviders().then((list) => (providers = list));
	});

	// Start again only when the component is given another item. Resetting on the first run would
	// wipe a picture that had already loaded (one from the browser's cache finishes before this
	// runs), and it would then stay hidden for good.
	let shownFor = untrack(() => nodeId);
	$effect(() => {
		if (nodeId === shownFor) return;
		shownFor = nodeId;
		thumbLoaded = false;
		fullLoaded = false;
		sourceFailed = false;
	});

	// A cached picture can finish before the page is listening for it. Whenever a picture is
	// known to have loaded its shape is kept, so the page that opens it can hold that space.
	function ifLoaded(done: () => void) {
		return (img: HTMLImageElement) => {
			if (img.complete && img.naturalWidth > 0) {
				rememberShape(nodeId, img.naturalWidth, img.naturalHeight);
				done();
			}
		};
	}
	const noteShape = (target: Element) => {
		const img = target as HTMLImageElement;
		rememberShape(nodeId, img.naturalWidth, img.naturalHeight);
	};

	// The loading state fills the space the picture will take, so nothing jumps when it arrives.
	// Until the cover's shape is known, it guesses one.
	// Where the person has already seen the picture (on a card), its own shape is held instead.
	const seen = $derived(hiRes ? holdShape(nodeId) : undefined);
	const waitingClass = $derived(
		hiRes ? (seen ? 'w-full rounded-xl' : 'aspect-[4/3] w-full rounded-xl lg:aspect-[3/4]') : ''
	);
</script>

<!-- `sized`: the pictures carry their width and height, so they hold the space themselves. -->
{#snippet waiting(overlay: boolean, sized = false)}
	<Skeleton
		data-testid="cover-loading"
		style={overlay || sized ? undefined : seen}
		class="{overlay ? 'col-start-1 row-start-1 size-full' : cls} {sized ? '' : waitingClass}"
	/>
{/snippet}

{#snippet sourceBadge(key: string | null | undefined)}
	{#if hiRes && key}
		<span
			data-testid="cover-source"
			class="pointer-events-none z-10 col-start-1 row-start-1 m-2 inline-flex h-6 items-center self-start justify-self-start rounded-full bg-black/80 px-2.5 text-xs font-medium text-white"
		>
			{sourceLabel(providers, key)}
		</span>
	{/if}
{/snippet}

{#snippet smallSourceBadge(key: string)}
	<!-- A dot with the source's initial; where the card is hovered or focused (it is a `group`), it
	     opens to say whose picture it is. -->
	<span
		data-testid="source-picture-mark"
		title="Picture from {sourceLabel(providers, key)}"
		class="pointer-events-none z-10 col-start-1 row-start-1 m-1 inline-flex h-4 max-w-[calc(100%-0.5rem)] items-center justify-center gap-1 self-start justify-self-start overflow-hidden rounded-full bg-black/80 px-[0.3125rem] text-[9px] leading-none font-semibold whitespace-nowrap text-white uppercase transition-[padding] group-focus-within:px-1.5 group-hover:px-1.5"
	>
		<span aria-hidden="true">{sourceLabel(providers, key).charAt(0)}</span>
		<span
			aria-hidden="true"
			class="hidden truncate font-medium tracking-normal normal-case group-focus-within:inline group-hover:inline pointer-coarse:hidden"
		>
			{sourceLabel(providers, key)}
		</span>
		<span class="sr-only">Picture from {sourceLabel(providers, key)}</span>
	</span>
{/snippet}

{#snippet picture(
	src: string,
	source: string | null = null,
	mark: string | null = null,
	onfail: (() => void) | null = null,
	srcset: string | undefined = undefined
)}
	<!-- A card's picture is held to its space: an auto row would grow to the picture's own height
	     and have the rest clipped, whole or cropped. -->
	<div
		class="grid {cls} {hiRes ? '' : 'grid-cols-1 grid-rows-1'} {fit && !hiRes ? 'bg-muted/40' : ''}"
	>
		{#if !thumbLoaded}
			{@render waiting(true)}
		{/if}
		<img
			{src}
			{srcset}
			sizes={srcset ? listSizes : undefined}
			alt=""
			class="col-start-1 row-start-1 {hiRes
				? 'w-full object-contain'
				: fit
					? 'size-full object-contain'
					: 'size-full object-cover'} transition-opacity duration-300 {thumbLoaded
				? 'opacity-100'
				: 'opacity-0'}"
			loading="lazy"
			decoding="async"
			onload={(e) => {
				noteShape(e.currentTarget);
				thumbLoaded = true;
			}}
			onerror={() => onfail?.()}
			{@attach ifLoaded(() => (thumbLoaded = true))}
		/>
		{@render sourceBadge(source)}
		{#if mark}
			{@render smallSourceBadge(mark)}
		{/if}
	</div>
{/snippet}

{#if thumbnailUrl !== undefined}
	{#if thumbnailUrl}
		{@render picture(thumbnailUrl, null, null, null, listSrcset)}
	{:else if sourcePicture && !sourceFailed}
		{@render picture(sourcePicture.url, null, sourcePicture.provider, () => (sourceFailed = true))}
	{:else}
		{@render children?.()}
	{/if}
{:else}
	{#await mediaPromise}
		{#if hiRes && preview}
			<div class="grid {cls}">
				<img
					src={preview}
					alt=""
					class="col-start-1 row-start-1 w-full object-contain"
					aria-hidden="true"
					onload={(e) => {
						noteShape(e.currentTarget);
						thumbLoaded = true;
					}}
					{@attach ifLoaded(() => (thumbLoaded = true))}
				/>
			</div>
		{:else if hiRes && previewSource}
			<div class="space-y-2">
				<img
					src={previewSource}
					alt=""
					aria-hidden="true"
					style={holdShape(nodeId)}
					class="w-full rounded-xl border bg-muted/30 object-cover"
				/>
			</div>
		{:else}
			{@render waiting(false)}
		{/if}
	{:then cover}
		{#if cover?.thumb}
			{#if hiRes && cover.full !== cover.thumb}
				{const sized = $derived(cover.width !== undefined && cover.height !== undefined)}
				<div class="grid {cls}">
					{#if !thumbLoaded}
						{@render waiting(true, sized)}
					{/if}
					<img
						src={cover.thumb}
						width={cover.width}
						height={cover.height}
						alt=""
						class="col-start-1 row-start-1 w-full object-contain {thumbLoaded
							? 'opacity-100'
							: 'opacity-0'}"
						aria-hidden="true"
						onload={(e) => {
							noteShape(e.currentTarget);
							thumbLoaded = true;
						}}
						{@attach ifLoaded(() => (thumbLoaded = true))}
					/>
					<img
						src={cover.full}
						srcset={cover.srcset}
						sizes={cover.srcset ? COVER_SIZES : undefined}
						width={cover.width}
						height={cover.height}
						alt=""
						class="col-start-1 row-start-1 w-full object-contain transition-opacity duration-500 {fullLoaded
							? 'opacity-100'
							: 'opacity-0'}"
						onload={(e) => {
							noteShape(e.currentTarget);
							fullLoaded = true;
						}}
						{@attach ifLoaded(() => (fullLoaded = true))}
						loading="eager"
					/>
					{@render sourceBadge(cover.source)}
				</div>
			{:else}
				{@render picture(cover.full ?? cover.thumb, cover.source)}
			{/if}
		{:else}
			{@render children?.()}
		{/if}
	{:catch}
		{@render children?.()}
	{/await}
{/if}

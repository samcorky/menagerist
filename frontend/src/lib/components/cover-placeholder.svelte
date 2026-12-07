<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { errorMessage } from '$lib/api/errors';
	import FileDrop from '$lib/components/file-drop.svelte';
	import TypeIcon from '$lib/components/type-icon.svelte';
	import { holdShape, rememberShape } from '$lib/cover-shape';
	import { uploadCover } from '$lib/node-cover-upload';
	import type { SourcePicture } from '$lib/source-picture';

	// Stands in for a missing cover: the item's type icon and colour, and a way to add a photo.
	let {
		nodeId,
		icon,
		colour,
		picture = null,
		onuploaded
	}: {
		nodeId: string;
		icon?: string | null;
		colour?: string | null;
		/** The source's picture, shown live until the person adds their own. */
		picture?: SourcePicture | null;
		onuploaded?: () => void;
	} = $props();

	let busy = $state(false);

	async function add(files: FileList | File[]) {
		const file = Array.from(files).find((f) => f.type.startsWith('image/'));
		if (!file) {
			toast.error('Choose an image to use as the cover');
			return;
		}
		busy = true;
		const result = await uploadCover(nodeId, file);
		busy = false;
		if (result.error || !result.data) {
			toast.error("Couldn't add the photo", { description: errorMessage(result.error) });
			return;
		}
		onuploaded?.();
	}
</script>

<div data-testid="cover-placeholder" class="space-y-2">
	{#if picture}
		<figure data-testid="source-picture" class="space-y-1">
			<div class="relative">
				<img
					src={picture.src}
					alt=""
					style={holdShape(nodeId)}
					class="w-full rounded-xl border bg-muted/30 object-cover"
					loading="lazy"
					onload={(e) => {
						const img = e.currentTarget as HTMLImageElement;
						rememberShape(nodeId, img.naturalWidth, img.naturalHeight);
					}}
				/>
				<span
					data-testid="source-picture-badge"
					class="pointer-events-none absolute top-2.5 left-2.5 inline-flex h-6 items-center rounded-full bg-black/80 px-2.5 text-xs font-medium text-white"
				>
					{picture.credit}
				</span>
			</div>
			<figcaption class="text-xs text-muted-foreground">
				Picture from
				{#if picture.href}
					<!-- eslint-disable svelte/no-navigation-without-resolve -- the source's own site, not an app route -->
					<a href={picture.href} target="_blank" rel="noopener noreferrer" class="underline">
						{picture.credit}
					</a>
					<!-- eslint-enable svelte/no-navigation-without-resolve -->
				{:else}
					{picture.credit}
				{/if}
			</figcaption>
		</figure>
	{:else}
		<div
			class="flex aspect-[4/3] items-center justify-center rounded-xl border bg-muted/30 lg:aspect-[3/4]"
		>
			<TypeIcon {icon} {colour} boxed class="size-24 rounded-3xl text-6xl" />
		</div>
	{/if}
	<FileDrop
		onFiles={add}
		multiple={false}
		accept="image/*"
		label="Add a photo"
		camera
		disabled={busy}
	/>
</div>

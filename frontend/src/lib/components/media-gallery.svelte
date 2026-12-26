<script lang="ts">
	import { runWithConcurrency } from '$lib/concurrency';
	import { offerPhotoPlace } from '$lib/photo-place.svelte';
	import { onDestroy, type Snippet } from 'svelte';
	import {
		X,
		ChevronDown,
		Plus,
		FolderInput,
		File as FileIcon,
		Star,
		Pencil,
		Download,
		Trash2,
		MoreVertical,
		MapIcon
	} from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { SvelteSet } from 'svelte/reactivity';
	import {
		listNodeMedia,
		listEdgeMedia,
		uploadAndAttachMedia,
		deleteMedia,
		setMediaCover,
		setMediaSet,
		clearMediaCover,
		updateMedia,
		type EnrichmentProviderResponse,
		type NodeMediaItemResponse
	} from '$lib/api/client';
	import { errorMessage, uploadErrorMessage } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import * as Collapsible from '$lib/components/ui/collapsible/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import * as Attachment from '$lib/components/ui/attachment/index.js';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import ConfirmDialog from './confirm-dialog.svelte';
	import FileDrop from './file-drop.svelte';
	import MediaViewer from './media-viewer.svelte';
	import PhotoMap from './photo-map.svelte';
	import { mapSource } from '$lib/field-types/location/map-source';
	import SourcePictures from './source-pictures.svelte';
	import { enrichmentProviders } from '$lib/provider-labels';
	import { sourceLabel } from '$lib/source-pictures';
	import { TILE_SIZES, thumbnailSrcset } from '$lib/thumbnail-sizes';
	import {
		acceptAttribute,
		acceptsFile,
		roomIn,
		takesWords,
		coverAllowed,
		destinations,
		groupBySet,
		setFor,
		type MediaSet
	} from '$lib/media-sets';
	import {
		deleteOutcome,
		deleteQuestion,
		FILES_OPEN_KEY,
		filesOpenFrom,
		selectionLabel
	} from '$lib/media-selection';

	let {
		targetId,
		targetType = 'node',
		sets = [],
		oncoverchange
	}: {
		/** The item, or the connection, whose files these are. */
		targetId: string;
		/** A connection's files are plain: no cover, no sets, no place taken from a photo. */
		targetType?: 'node' | 'edge';
		/** The item type's media sets, in order. With none, the item has one gallery. */
		sets?: readonly MediaSet[];
		/** Called after the item's cover changes here (set, removed, deleted or uploaded as one). */
		oncoverchange?: () => void;
	} = $props();

	type UploadingEntry = {
		id: string;
		name: string;
		progress: 'uploading' | 'error';
		/** The set it is going into: a media field's key, or null for the default set. */
		fieldKey: string | null;
		previewUrl?: string;
		/** Why it failed, shown on the card. */
		message?: string;
	};

	let assets = $state<NodeMediaItemResponse[]>([]);
	let uploading = $state<UploadingEntry[]>([]);
	let loading = $state(true);
	let deleteTarget = $state<NodeMediaItemResponse | null>(null);
	let deleting = $state(false);
	let renameTarget = $state<NodeMediaItemResponse | null>(null);
	let renameValue = $state('');
	let renameSaving = $state(false);
	let renameInput = $state<HTMLInputElement | null>(null);

	// The sources that are on: to name where a kept picture came from, and to offer its siblings.
	let providers = $state<EnrichmentProviderResponse[]>([]);
	$effect(() => {
		void enrichmentProviders().then((list) => (providers = list));
	});

	// A map of where the pictures were taken, offered when maps are on and there are pictures.
	let mapsOn = $state(false);
	void mapSource().then((tiles) => (mapsOn = tiles !== null));
	let showMap = $state(false);

	let viewerOpen = $state(false);
	let viewerIndex = $state(0);

	// Select mode: tick several files to download or delete them together.
	let selecting = $state(false);
	const picked = new SvelteSet<string>();
	let bulkDeleteOpen = $state(false);
	let bulkBusy = $state(false);
	// The set a file is being dragged over, so the whole area can show it will take it.
	let dragOverSet = $state<string | null>(null);

	// Whether the Files section is open is remembered for the person, not per item.
	let filesOpen = $state(readFilesOpen());

	function readFilesOpen() {
		try {
			return filesOpenFrom(localStorage.getItem(FILES_OPEN_KEY));
		} catch {
			return true;
		}
	}

	function rememberFilesOpen(open: boolean) {
		filesOpen = open;
		try {
			localStorage.setItem(FILES_OPEN_KEY, open ? 'open' : 'closed');
		} catch {
			// Not remembered, which only means it starts open next time.
		}
	}

	function makeUploadId() {
		if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
			return crypto.randomUUID();
		}
		return `${Date.now()}-${Math.random().toString(16).slice(2)}-${Math.random().toString(16).slice(2)}`;
	}

	const displayAssets = $derived.by(() => {
		const seen = new SvelteSet<string>();
		const result: NodeMediaItemResponse[] = [];
		for (const asset of assets) {
			if (!seen.has(asset.id)) {
				seen.add(asset.id);
				result.push(asset);
			}
		}
		return result;
	});

	const coverIds = $derived(
		new SvelteSet(assets.filter((a) => a.attribute_key === 'cover').map((a) => a.id))
	);

	// Images render as media cards; everything else (PDFs, docs, ...) as a smaller row below.
	const displayImages = $derived(displayAssets.filter(isImage));
	const displayFiles = $derived(displayAssets.filter((a) => !isImage(a)));
	const uploadingImages = $derived(uploading.filter((u) => u.previewUrl !== undefined));
	const uploadingFiles = $derived(uploading.filter((u) => u.previewUrl === undefined));

	// With sets, each has its own section. The viewer walks the pictures in the order shown.
	const groups = $derived(groupBySet(sets, displayAssets));
	// How many files each set holds, uploads under way included, for its limit.
	const counts = $derived(
		Object.fromEntries(
			groups.flatMap((group) => {
				const key = group.set?.key;
				return key
					? [[key, group.files.length + uploading.filter((u) => u.fieldKey === key).length]]
					: [];
			})
		) as Record<string, number>
	);
	const viewerImages = $derived(groups.flatMap((group) => group.files.filter(isImage)));

	async function loadMedia() {
		loading = true;
		const result =
			targetType === 'edge'
				? await listEdgeMedia({ path: { edge_id: targetId } })
				: await listNodeMedia({ path: { node_id: targetId } });
		if (result.data) assets = result.data;
		loading = false;
	}

	$effect(() => {
		void loadMedia();
	});

	async function uploadFiles(files: FileList | File[], fieldKey: string | null = null) {
		const target = setFor(sets, fieldKey);
		const all = Array.from(files);
		const fitting = all.filter((f) => acceptsFile(target, f.type));
		if (fitting.length < all.length) {
			toast.error(`${target?.label ?? 'This set'} takes ${takesWords(target)} only`, {
				description: 'The other files were left out.'
			});
		}
		const room = roomIn(target, target ? (counts[target.key] ?? 0) : 0);
		const list = room === Infinity ? fitting : fitting.slice(0, room);
		if (list.length < fitting.length) {
			toast.error(`${target?.label} holds up to ${target?.max}`, {
				description: 'The other files were left out.'
			});
		}
		if (list.length === 0) return;

		const entries: UploadingEntry[] = list.map((f) => ({
			id: makeUploadId(),
			name: f.name,
			progress: 'uploading',
			fieldKey,
			...(f.type.startsWith('image/') ? { previewUrl: URL.createObjectURL(f) } : {})
		}));
		uploading = [...uploading, ...entries];

		const hasExistingCover = coverIds.size > 0;
		const firstImageIndex =
			targetType === 'edge' || hasExistingCover || !coverAllowed(target)
				? -1
				: list.findIndex((f) => f.type.startsWith('image/'));
		const attributeKeys: ('cover' | undefined)[] = list.map((_, i) =>
			i === firstImageIndex ? 'cover' : undefined
		);

		await runWithConcurrency(list, 3, async (file, i) => {
			const entry = entries[i];
			const attributeKey = attributeKeys[i];

			const result = await uploadAndAttachMedia({
				body: {
					file,
					target_type: targetType,
					target_id: targetId,
					...(fieldKey ? { field_key: fieldKey } : {}),
					...(attributeKey ? { attribute_key: attributeKey } : {})
				}
			});

			if (result.error || !result.data) {
				const message = uploadErrorMessage(result);
				uploading = uploading.map((u) =>
					u.id === entry.id ? { ...u, progress: 'error', message } : u
				);
				toast.error(`Failed to upload ${file.name}`, { description: message });
			} else {
				uploading = uploading.filter((u) => u.id !== entry.id);
				if (entry.previewUrl) URL.revokeObjectURL(entry.previewUrl);
				await loadMedia();
				if (attributeKey === 'cover') oncoverchange?.();
				void offerPhotoPlace(targetId, result.data.taken_at, targetType);
			}
		});
	}

	onDestroy(() => {
		for (const u of uploading) {
			if (u.previewUrl) URL.revokeObjectURL(u.previewUrl);
		}
	});

	async function confirmDelete() {
		const asset = deleteTarget;
		if (!asset) return;
		deleting = true;
		const wasCover = coverIds.has(asset.id);
		const removed = assets.filter((a) => a.id === asset.id);
		assets = assets.filter((a) => a.id !== asset.id);
		const result = await deleteMedia({ path: { asset_id: asset.id } });
		if (result.error) {
			assets = [...assets, ...removed];
			toast.error('Delete failed', { description: errorMessage(result.error) });
		} else if (wasCover) {
			oncoverchange?.();
		}
		deleting = false;
		deleteTarget = null;
	}

	function downloadAsset(asset: NodeMediaItemResponse) {
		const a = document.createElement('a');
		a.href = asset.content_url;
		a.download = asset.filename;
		a.click();
	}

	async function setCover(asset: NodeMediaItemResponse) {
		const result = await setMediaCover({
			path: { asset_id: asset.id },
			body: { target_type: 'node', target_id: targetId }
		});
		if (result.error) {
			toast.error('Failed to set cover', { description: errorMessage(result.error) });
			return;
		}
		await loadMedia();
		oncoverchange?.();
	}

	async function removeCover(asset: NodeMediaItemResponse) {
		const result = await clearMediaCover({
			path: { asset_id: asset.id },
			query: { target_type: 'node', target_id: targetId }
		});
		if (result.error) {
			toast.error('Failed to remove cover', { description: errorMessage(result.error) });
			return;
		}
		await loadMedia();
		oncoverchange?.();
	}

	function startRename(asset: NodeMediaItemResponse) {
		renameTarget = asset;
		renameValue = asset.filename;
	}

	function cancelRename() {
		renameTarget = null;
	}

	async function saveRename(event?: SubmitEvent) {
		event?.preventDefault();
		const asset = renameTarget;
		if (!asset) return;
		const trimmed = renameValue.trim();
		if (!trimmed || trimmed === asset.filename) {
			cancelRename();
			return;
		}

		renameSaving = true;
		const result = await updateMedia({
			path: { asset_id: asset.id },
			body: { filename: trimmed }
		});
		renameSaving = false;

		if (result.response?.status === 412) {
			toast.error('Edit conflict', {
				description: 'This file was updated elsewhere - refresh to see the latest version.'
			});
		} else if (result.error || !result.data) {
			toast.error('Rename failed', { description: errorMessage(result.error) });
		} else {
			const updated = result.data;
			assets = assets.map((a) => (a.id === asset.id ? { ...a, ...updated } : a));
		}

		cancelRename();
	}

	$effect(() => {
		if (renameTarget) renameInput?.focus();
	});

	async function moveToSet(asset: NodeMediaItemResponse, key: string | null) {
		const into = setFor(sets, key);
		if (into && roomIn(into, counts[into.key] ?? 0) === 0) {
			toast.error(`${into.label} holds up to ${into.max}`);
			return;
		}
		// A picture that is the cover cannot go into a set that never supplies one.
		if (coverIds.has(asset.id) && !coverAllowed(setFor(sets, key))) await removeCover(asset);
		const result = await setMediaSet({
			path: { asset_id: asset.id },
			body: { target_type: 'node', target_id: targetId, field_key: key }
		});
		if (result.error) {
			toast.error("Couldn't move it", { description: errorMessage(result.error) });
			return;
		}
		assets = assets.map((a) => (a.id === asset.id ? { ...a, field_key: key } : a));
		toast.success(`Moved to ${setFor(sets, key)?.label ?? 'Photos'}`);
	}

	// The + beside a set's name opens the file chooser for it, with no drop zone in the way.
	function chooseFiles(fieldKey: string | null, accept: string | undefined) {
		const input = document.createElement('input');
		input.type = 'file';
		input.multiple = true;
		if (accept) input.accept = accept;
		input.onchange = () => {
			if (input.files) void uploadFiles(input.files, fieldKey);
		};
		input.click();
	}

	function removeUpload(entry: UploadingEntry) {
		if (entry.previewUrl) URL.revokeObjectURL(entry.previewUrl);
		uploading = uploading.filter((u) => u.id !== entry.id);
	}

	function togglePick(asset: NodeMediaItemResponse, on: boolean) {
		if (on) picked.add(asset.id);
		else picked.delete(asset.id);
	}

	function endSelecting() {
		selecting = false;
		picked.clear();
	}

	function downloadPicked() {
		const chosen = displayAssets.filter((asset) => picked.has(asset.id));
		// A short gap between files, as browsers hold back a burst of downloads.
		chosen.forEach((asset, position) => setTimeout(() => downloadAsset(asset), position * 250));
	}

	async function confirmBulkDelete() {
		const chosen = displayAssets.filter((asset) => picked.has(asset.id));
		bulkBusy = true;
		let failed = 0;
		let coverChanged = false;
		for (const asset of chosen) {
			const result = await deleteMedia({ path: { asset_id: asset.id } });
			if (result.error) failed += 1;
			else if (coverIds.has(asset.id)) coverChanged = true;
		}
		await loadMedia();
		bulkBusy = false;
		bulkDeleteOpen = false;
		const outcome = deleteOutcome(chosen.length, failed);
		if (outcome.ok) toast.success(outcome.text);
		else toast.error(outcome.text);
		endSelecting();
		if (coverChanged) oncoverchange?.();
	}

	function openViewer(asset: NodeMediaItemResponse) {
		viewerIndex = Math.max(
			viewerImages.findIndex((image) => image.id === asset.id),
			0
		);
		viewerOpen = true;
	}

	function isImage(asset: NodeMediaItemResponse) {
		return asset.content_type.startsWith('image/');
	}

	function formatSize(bytes: number) {
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
		return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
	}
</script>

{#snippet groupContent(
	images: NodeMediaItemResponse[],
	imageUploads: UploadingEntry[],
	files: NodeMediaItemResponse[],
	fileUploads: UploadingEntry[],
	dropTile: Snippet | null = null
)}
	<!-- Images: media cards in a grid, with a card-sized place to add more last -->
	{#if images.length > 0 || imageUploads.length > 0 || dropTile}
		<div class="grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-3">
			{#each imageUploads as u (u.id)}
				<Attachment.Root
					orientation="vertical"
					state={u.progress}
					class="w-full has-data-[slot=attachment-content]:w-full"
				>
					<Attachment.Media variant="image">
						<img src={u.previewUrl} alt={u.name} class="opacity-60" />
					</Attachment.Media>
					<Attachment.Content>
						<Attachment.Title>{u.name}</Attachment.Title>
						<Attachment.Description>
							{u.progress === 'error' ? (u.message ?? 'Upload failed') : 'Uploading…'}
						</Attachment.Description>
					</Attachment.Content>
					{#if u.progress === 'error'}
						<Attachment.Actions>
							<Attachment.Action
								onclick={() => removeUpload(u)}
								aria-label="Remove failed upload {u.name}"
							>
								<X />
							</Attachment.Action>
						</Attachment.Actions>
					{/if}
				</Attachment.Root>
			{/each}

			{#each images as asset (asset.id)}
				<Attachment.Root
					orientation="vertical"
					state="done"
					class="w-full has-data-[slot=attachment-content]:w-full {picked.has(asset.id)
						? 'ring-2 ring-primary'
						: ''}"
				>
					<Attachment.Trigger
						onclick={() =>
							selecting ? togglePick(asset, !picked.has(asset.id)) : openViewer(asset)}
						aria-label={selecting ? `Select ${asset.filename}` : `View ${asset.filename}`}
					/>
					<Attachment.Media variant="image">
						<img
							src={asset.thumbnail_url ?? asset.content_url}
							srcset={thumbnailSrcset(asset)}
							sizes={TILE_SIZES}
							alt={asset.filename}
							loading="lazy"
						/>
					</Attachment.Media>
					{#if selecting}
						<Checkbox
							class="absolute top-3.5 right-3.5 z-10 bg-background"
							checked={picked.has(asset.id)}
							onCheckedChange={(on) => togglePick(asset, on === true)}
							aria-label="Select {asset.filename}"
						/>
					{/if}
					<div class="flex w-full min-w-0 items-start gap-1">
						<Attachment.Content>
							<Attachment.Title class="line-clamp-2 break-words whitespace-normal">
								{asset.filename}
							</Attachment.Title>
							<Attachment.Description>{formatSize(asset.size)}</Attachment.Description>
							{#if asset.source_provider}
								<span
									class="block truncate text-xs text-muted-foreground"
									data-testid="file-source"
								>
									From {sourceLabel(providers, asset.source_provider)}
								</span>
							{/if}
							{#if coverIds.has(asset.id)}
								<span
									data-testid="cover-badge"
									class="flex items-center gap-0.5 text-xs font-medium text-foreground"
								>
									<Star class="size-3 fill-current" aria-hidden="true" />Cover
								</span>
							{/if}
						</Attachment.Content>
						{#if !selecting}
							<DropdownMenu.Root>
								<DropdownMenu.Trigger>
									{#snippet child({ props })}
										<Button
											{...props}
											variant="ghost"
											size="icon"
											class="relative z-20 size-7 shrink-0"
											aria-label="More actions for {asset.filename}"
										>
											<MoreVertical />
										</Button>
									{/snippet}
								</DropdownMenu.Trigger>
								<DropdownMenu.Content align="end">
									<DropdownMenu.Item onSelect={() => openViewer(asset)}>Open</DropdownMenu.Item>
									{#if targetType === 'node' && (coverAllowed(setFor(sets, asset.field_key)) || coverIds.has(asset.id))}
										<DropdownMenu.Item
											onSelect={() =>
												coverIds.has(asset.id) ? removeCover(asset) : setCover(asset)}
										>
											<Star class="size-4" />
											{coverIds.has(asset.id) ? 'Remove as cover' : 'Set as cover'}
										</DropdownMenu.Item>
									{/if}
									<DropdownMenu.Item onSelect={() => startRename(asset)}>
										<Pencil class="size-4" />
										Rename
									</DropdownMenu.Item>
									<DropdownMenu.Item onSelect={() => downloadAsset(asset)}>
										<Download class="size-4" />
										Download
									</DropdownMenu.Item>
									{#each destinations(sets, asset, counts) as dest (dest.key ?? 'default')}
										<DropdownMenu.Item onSelect={() => moveToSet(asset, dest.key)}>
											<FolderInput class="size-4" />
											Move to {dest.label}
										</DropdownMenu.Item>
									{/each}
									<DropdownMenu.Item variant="destructive" onSelect={() => (deleteTarget = asset)}>
										<Trash2 class="size-4" />
										Delete
									</DropdownMenu.Item>
								</DropdownMenu.Content>
							</DropdownMenu.Root>
						{/if}
					</div>
				</Attachment.Root>
			{/each}
			{#if dropTile}
				<div class="w-30 max-w-full">{@render dropTile()}</div>
			{/if}
		</div>
	{/if}

	<!-- Other files: smaller rows below, in a section that can be folded away -->
	{#if files.length > 0 || fileUploads.length > 0}
		<Collapsible.Root open={filesOpen} onOpenChange={rememberFilesOpen}>
			<Collapsible.Trigger
				class="flex items-center gap-1.5 rounded-md py-1 text-sm font-medium text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:outline-none pointer-coarse:min-h-11"
				data-testid="files-toggle"
			>
				<ChevronDown class="size-4 transition-transform {filesOpen ? '' : '-rotate-90'}" />
				Files ({files.length + fileUploads.length})
			</Collapsible.Trigger>
			<Collapsible.Content class="-m-1 p-1 pt-2">
				<div class="flex flex-col gap-2">
					{#each fileUploads as u (u.id)}
						<Attachment.Root size="sm" state={u.progress} class="w-full">
							<Attachment.Media>
								{#if u.progress === 'error'}
									<X class="text-destructive" />
								{:else}
									<Spinner />
								{/if}
							</Attachment.Media>
							<Attachment.Content>
								<Attachment.Title>{u.name}</Attachment.Title>
								<Attachment.Description>
									{u.progress === 'error' ? (u.message ?? 'Upload failed') : 'Uploading…'}
								</Attachment.Description>
							</Attachment.Content>
							{#if u.progress === 'error'}
								<Attachment.Actions>
									<Attachment.Action
										onclick={() => removeUpload(u)}
										aria-label="Remove failed upload {u.name}"
									>
										<X />
									</Attachment.Action>
								</Attachment.Actions>
							{/if}
						</Attachment.Root>
					{/each}

					{#each files as asset (asset.id)}
						<Attachment.Root
							size="sm"
							state="done"
							class="w-full {picked.has(asset.id) ? 'ring-2 ring-primary' : ''}"
						>
							{#if selecting}
								<Checkbox
									class="shrink-0 bg-background"
									checked={picked.has(asset.id)}
									onCheckedChange={(on) => togglePick(asset, on === true)}
									aria-label="Select {asset.filename}"
								/>
							{/if}
							<Attachment.Media>
								<FileIcon />
							</Attachment.Media>
							<Attachment.Content>
								<Attachment.Title>{asset.filename}</Attachment.Title>
								<Attachment.Description>{formatSize(asset.size)}</Attachment.Description>
							</Attachment.Content>
							{#if !selecting}
								<Attachment.Actions>
									<DropdownMenu.Root>
										<DropdownMenu.Trigger>
											{#snippet child({ props })}
												<Attachment.Action
													{...props}
													aria-label="More actions for {asset.filename}"
												>
													<MoreVertical />
												</Attachment.Action>
											{/snippet}
										</DropdownMenu.Trigger>
										<DropdownMenu.Content align="end">
											<DropdownMenu.Item onSelect={() => startRename(asset)}>
												<Pencil class="size-4" />
												Rename
											</DropdownMenu.Item>
											<DropdownMenu.Item onSelect={() => downloadAsset(asset)}>
												<Download class="size-4" />
												Download
											</DropdownMenu.Item>
											{#each destinations(sets, asset, counts) as dest (dest.key ?? 'default')}
												<DropdownMenu.Item onSelect={() => moveToSet(asset, dest.key)}>
													<FolderInput class="size-4" />
													Move to {dest.label}
												</DropdownMenu.Item>
											{/each}
											<DropdownMenu.Item
												variant="destructive"
												onSelect={() => (deleteTarget = asset)}
											>
												<Trash2 class="size-4" />
												Delete
											</DropdownMenu.Item>
										</DropdownMenu.Content>
									</DropdownMenu.Root>
								</Attachment.Actions>
							{/if}
						</Attachment.Root>
					{/each}
				</div>
			</Collapsible.Content>
		</Collapsible.Root>
	{/if}
{/snippet}

<div class="space-y-4">
	{#if sets.length === 0}
		<FileDrop onFiles={(picked) => uploadFiles(picked)} />
	{/if}

	<!-- Loading skeleton -->
	{#if loading}
		<div class="grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-3">
			{#each [1, 2, 3] as s (s)}
				<div class="aspect-square animate-pulse rounded-2xl bg-muted"></div>
			{/each}
		</div>
	{:else if sets.length > 0 || displayImages.length > 0 || displayFiles.length > 0 || uploading.length > 0}
		<!-- Select mode: tick files to act on several at once -->
		{#if displayAssets.length > 0}
			<div class="flex flex-wrap items-center justify-end gap-2" data-testid="media-toolbar">
				{#if selecting}
					<span class="mr-auto text-sm font-medium" aria-live="polite">
						{selectionLabel(picked.size)}
					</span>
					<Button
						variant="outline"
						size="sm"
						onclick={() => displayAssets.forEach((asset) => picked.add(asset.id))}
					>
						Select all
					</Button>
					<Button variant="outline" size="sm" onclick={endSelecting}>Cancel</Button>
				{:else}
					{#if mapsOn && displayImages.length > 0}
						<Button
							variant="outline"
							size="sm"
							class="mr-auto"
							aria-pressed={showMap}
							onclick={() => (showMap = !showMap)}
						>
							<MapIcon /> Map
						</Button>
					{/if}
					<Button variant="outline" size="sm" onclick={() => (selecting = true)}>Select</Button>
				{/if}
			</div>
		{/if}
		{#if showMap && mapsOn && displayImages.length > 0}
			<PhotoMap photos={displayImages} onopen={openViewer} />
		{/if}

		{#if sets.length === 0}
			{@render groupContent(displayImages, uploadingImages, displayFiles, uploadingFiles)}
		{:else}
			{#each groups as group (group.set?.key ?? 'default')}
				{const key = $derived(group.set?.key ?? null)}
				<section
					aria-label={group.set?.label ?? 'Photos'}
					data-testid="media-set"
					class="space-y-3"
				>
					<!-- The whole set takes a drop; the tile is where a person looks, or taps, to add. -->
					<div
						role="presentation"
						data-testid="media-set-drop"
						class="space-y-3 rounded-2xl transition-shadow {dragOverSet === (key ?? 'default')
							? 'ring-2 ring-primary/40 ring-offset-4'
							: ''}"
						ondragover={(e) => {
							if (!e.dataTransfer?.types.includes('Files')) return;
							e.preventDefault();
							dragOverSet = key ?? 'default';
						}}
						ondragleave={(e) => {
							if (!e.currentTarget.contains(e.relatedTarget as Node | null)) dragOverSet = null;
						}}
						ondrop={(e) => {
							dragOverSet = null;
							// The tile handles a drop on itself; this takes the rest of the area.
							if (e.defaultPrevented || !e.dataTransfer?.files.length) return;
							e.preventDefault();
							void uploadFiles(e.dataTransfer.files, key);
						}}
					>
						<div class="flex items-center justify-between gap-2">
							<h3 class="text-sm font-semibold">
								{group.set?.label ?? 'Photos'}
								<span class="font-normal text-muted-foreground">
									({group.files.length}{group.set?.max ? ` of ${group.set.max}` : ''})
								</span>
							</h3>
							<Button
								variant="ghost"
								size="icon"
								class="size-7 pointer-coarse:size-11"
								aria-label="Add files to {group.set?.label ?? 'Photos'}"
								title="Add files"
								disabled={group.set ? roomIn(group.set, counts[group.set.key] ?? 0) === 0 : false}
								onclick={() => chooseFiles(key, acceptAttribute(group.set))}
							>
								<Plus />
							</Button>
						</div>
						{#snippet dropTile()}
							<FileDrop
								tile
								onFiles={(picked) => uploadFiles(picked, key)}
								accept={acceptAttribute(group.set)}
								disabled={group.set ? roomIn(group.set, counts[group.set.key] ?? 0) === 0 : false}
							/>
						{/snippet}
						{@render groupContent(
							group.files.filter(isImage),
							uploadingImages.filter((u) => u.fieldKey === key),
							group.files.filter((f) => !isImage(f)),
							uploadingFiles.filter((u) => u.fieldKey === key),
							dropTile
						)}
					</div>
				</section>
			{/each}
		{/if}

		{#if selecting}
			<div
				data-testid="media-bulk-bar"
				class="sticky bottom-2 z-10 flex items-center justify-end gap-2 rounded-2xl border bg-background p-2 shadow-sm"
			>
				<span class="mr-auto pl-2 text-sm">{selectionLabel(picked.size)}</span>
				<Button variant="outline" size="sm" disabled={picked.size === 0} onclick={downloadPicked}>
					<Download /> Download
				</Button>
				<Button
					variant="destructive"
					size="sm"
					disabled={picked.size === 0}
					onclick={() => (bulkDeleteOpen = true)}
				>
					<Trash2 /> Delete
				</Button>
			</div>
		{/if}
	{:else}
		<p class="text-center text-xs text-muted-foreground">No files attached yet.</p>
	{/if}

	{#if targetType === 'node'}
		<SourcePictures
			nodeId={targetId}
			{sets}
			assets={displayAssets}
			{providers}
			{counts}
			hasCover={coverIds.size > 0}
			onsaved={async (asCover) => {
				await loadMedia();
				if (asCover) oncoverchange?.();
			}}
		/>
	{/if}
</div>

<MediaViewer
	nodeId={targetType === 'node' ? targetId : undefined}
	edgeId={targetType === 'edge' ? targetId : undefined}
	bind:open={viewerOpen}
	bind:index={viewerIndex}
	items={viewerImages}
	{coverIds}
	oncover={(asset) => (coverIds.has(asset.id) ? removeCover(asset) : setCover(asset))}
	ondownload={downloadAsset}
	onrename={startRename}
	ondelete={(asset) => (deleteTarget = asset)}
/>

<ResponsiveDialog.Root
	open={renameTarget !== null}
	onOpenChange={(v) => {
		if (!v) cancelRename();
	}}
>
	<ResponsiveDialog.Content title="Rename file" size="sm">
		<form class="mt-4 space-y-4" onsubmit={saveRename}>
			<Input
				bind:value={renameValue}
				bind:ref={renameInput}
				aria-label="Filename"
				onkeydown={(e) => {
					if (e.key === 'Escape') cancelRename();
				}}
			/>
			<div class="flex justify-end gap-2">
				<Button type="button" variant="outline" onclick={cancelRename}>Cancel</Button>
				<Button type="submit" disabled={renameSaving || !renameValue.trim()}>
					{renameSaving ? 'Saving…' : 'Save'}
				</Button>
			</div>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

<ConfirmDialog
	open={deleteTarget !== null}
	title="Delete file?"
	description={deleteTarget ? `${deleteTarget.filename} will be permanently deleted.` : undefined}
	busy={deleting}
	busyLabel="Deleting…"
	confirmLabel="Delete"
	onOpenChange={(v) => {
		if (!v) deleteTarget = null;
	}}
	onConfirm={confirmDelete}
/>

<ConfirmDialog
	open={bulkDeleteOpen}
	title={deleteQuestion(picked.size)}
	description="They will be permanently deleted."
	busy={bulkBusy}
	busyLabel="Deleting…"
	confirmLabel="Delete"
	onOpenChange={(v) => {
		if (!v && !bulkBusy) bulkDeleteOpen = false;
	}}
	onConfirm={confirmBulkDelete}
/>

<script lang="ts">
	import { Check, ChevronDown, FolderInput } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { SvelteSet } from 'svelte/reactivity';
	import {
		listItemSources,
		lookUpSourceRecord,
		refreshItemLinks,
		saveSourcePicture,
		type EnrichmentProviderResponse,
		type NodeMediaItemResponse,
		type SourceRecordResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import ConfirmDialog from '$lib/components/confirm-dialog.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as Collapsible from '$lib/components/ui/collapsible/index.js';
	import * as DropdownMenu from '$lib/components/ui/dropdown-menu/index.js';
	import { acceptsFile, roomIn, type MediaSet } from '$lib/media-sets';
	import { offersFrom, type SourcePictureOffer } from '$lib/source-pictures';

	// What the sources an item is matched to have for it, shown live and credited, each with a way
	// to keep it as the item's own (#1205). Where a source's terms do not let its pictures be saved,
	// keeping one is still the person's choice, as downloading and uploading it would be, and the
	// app warns first.
	let {
		nodeId,
		sets,
		assets,
		providers,
		counts,
		hasCover,
		onsaved
	}: {
		nodeId: string;
		sets: readonly MediaSet[];
		assets: readonly NodeMediaItemResponse[];
		providers: readonly EnrichmentProviderResponse[];
		/** How many files each set holds, for its limit. */
		counts: Readonly<Record<string, number>>;
		hasCover: boolean;
		/** Called after a picture is kept, so the item's media is read again. */
		onsaved: (asCover: boolean) => void;
	} = $props();

	let views = $state<SourceRecordResponse[]>([]);
	// Open to start with when the item has no cover, so one can be picked; shut when it has.
	let open = $state<boolean | null>(null);
	let busy = $state<string | null>(null);

	// A picture the source cannot serve (an author with no photo) is not offered to be kept.
	const unreadable = new SvelteSet<string>();
	const keyOf = (offer: SourcePictureOffer) => `${offer.provider}:${offer.ref}`;
	const offers = $derived(
		offersFrom(views, providers, assets).filter((offer) => !unreadable.has(keyOf(offer)))
	);
	const expanded = $derived(open ?? !hasCover);
	const setsTaking = $derived(
		sets.filter((set) => acceptsFile(set, 'image/jpeg') && roomIn(set, counts[set.key] ?? 0) > 0)
	);

	$effect(() => {
		const id = nodeId;
		let current = true;
		void (async () => {
			const sources = await listItemSources({ path: { item_id: id } });
			const linked = (sources.data ?? []).filter((source) => source.link !== null);
			// A match made before pictures were remembered gets its picture now, so its card can show
			// it. The server reads it from the source itself; a failure changes nothing here.
			if (linked.length > 0) void refreshItemLinks({ path: { item_id: id }, body: {} });
			const found = await Promise.all(
				linked.map((source) =>
					lookUpSourceRecord({
						path: {
							provider: source.provider,
							kind: source.link!.kind,
							external_id: source.link!.external_id
						}
					})
				)
			);
			if (!current) return;
			views = found.flatMap((result) => (result.data ? [result.data] : []));
		})();
		return () => (current = false);
	});

	// A keep waiting on the person's word, for a picture whose source does not let it be saved.
	let pending = $state<{
		offer: SourcePictureOffer;
		fieldKey: string | null;
		asCover: boolean;
	} | null>(null);

	function ask(offer: SourcePictureOffer, fieldKey: string | null, asCover: boolean) {
		if (offer.restricted) pending = { offer, fieldKey, asCover };
		else void keep(offer, fieldKey, asCover);
	}

	async function keep(offer: SourcePictureOffer, fieldKey: string | null, asCover: boolean) {
		busy = `${offer.provider}:${offer.ref}`;
		const result = await saveSourcePicture({
			path: { item_id: nodeId },
			body: { provider: offer.provider, ref: offer.ref, field_key: fieldKey, as_cover: asCover }
		});
		busy = null;
		if (result.error) {
			toast.error("Couldn't keep the picture", {
				description: result.response ? errorMessage(result.error) : networkAwareError(result).title
			});
			return;
		}
		const where = fieldKey
			? (sets.find((set) => set.key === fieldKey)?.label ?? 'the set')
			: 'Photos';
		toast.success(asCover ? 'Kept as the cover' : `Added to ${where}`);
		onsaved(asCover);
	}
</script>

{#if offers.length > 0}
	<section aria-label="From your sources" data-testid="source-pictures" class="space-y-2">
		<Collapsible.Root open={expanded} onOpenChange={(value) => (open = value)}>
			<Collapsible.Trigger
				class="flex items-center gap-1.5 rounded-md py-1 text-sm font-semibold hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:outline-none pointer-coarse:min-h-11"
				data-testid="source-pictures-toggle"
			>
				<ChevronDown class="size-4 transition-transform {expanded ? '' : '-rotate-90'}" />
				From your sources
				<span class="font-normal text-muted-foreground">({offers.length})</span>
			</Collapsible.Trigger>
			<Collapsible.Content class="-m-1 space-y-3 p-1 pt-2">
				<p class="text-xs text-muted-foreground">
					Shown live from where they come from. They are not yours until you keep one.
				</p>
				<div class="grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-3">
					{#each offers as offer (`${offer.provider}:${offer.ref}`)}
						<div
							class="flex w-full min-w-0 flex-col gap-1.5 rounded-2xl border bg-card p-2"
							data-testid="source-picture-card"
						>
							<div class="relative overflow-hidden rounded-xl bg-muted/40">
								<img
									src={offer.src}
									alt=""
									loading="lazy"
									onerror={() => unreadable.add(keyOf(offer))}
									class="aspect-square w-full object-cover"
								/>
								<span
									class="absolute top-1.5 left-1.5 block max-w-[calc(100%-0.75rem)] truncate rounded-full bg-black/80 px-2 py-0.5 text-xs leading-4 font-medium text-white"
								>
									{offer.label}
								</span>
							</div>
							{#if offer.saved}
								<span class="flex items-center gap-1 px-1 text-xs text-muted-foreground">
									<Check class="size-3" aria-hidden="true" /> Saved
								</span>
							{:else}
								<div class="flex flex-col gap-1">
									{#if offer.restricted}
										<span class="px-1 text-xs text-muted-foreground">
											Its terms don't allow saving
										</span>
									{/if}
									<Button
										size="sm"
										variant="outline"
										class="h-auto min-h-7 w-full px-2 py-1 text-xs leading-tight whitespace-normal pointer-coarse:min-h-11"
										disabled={busy !== null}
										onclick={() => ask(offer, null, true)}
									>
										Use as cover
									</Button>
									<DropdownMenu.Root>
										<DropdownMenu.Trigger>
											{#snippet child({ props })}
												<Button
													{...props}
													size="sm"
													variant="ghost"
													class="h-auto min-h-7 w-full px-2 py-1 text-xs leading-tight whitespace-normal pointer-coarse:min-h-11"
													aria-label="More ways to keep the {offer.label} picture"
													disabled={busy !== null}
												>
													Add to <ChevronDown class="size-3" aria-hidden="true" />
												</Button>
											{/snippet}
										</DropdownMenu.Trigger>
										<DropdownMenu.Content align="end">
											<DropdownMenu.Item onSelect={() => ask(offer, null, false)}>
												<FolderInput class="size-4" /> Add to Photos
											</DropdownMenu.Item>
											{#each setsTaking as set (set.key)}
												<DropdownMenu.Item onSelect={() => ask(offer, set.key, false)}>
													<FolderInput class="size-4" /> Add to {set.label}
												</DropdownMenu.Item>
											{/each}
										</DropdownMenu.Content>
									</DropdownMenu.Root>
								</div>
							{/if}
						</div>
					{/each}
				</div>
			</Collapsible.Content>
		</Collapsible.Root>
	</section>
{/if}

<ConfirmDialog
	open={pending !== null}
	title="Keep a copy of this {pending?.offer.label ?? ''} picture?"
	description="{pending?.offer.label ??
		'This source'}'s terms don't allow saving its pictures. Keeping a copy is your choice, as downloading and uploading it would be, and using it within those terms is up to you."
	confirmLabel="Keep a copy"
	onOpenChange={(open) => {
		if (!open) pending = null;
	}}
	onConfirm={() => {
		const chosen = pending;
		pending = null;
		if (chosen) void keep(chosen.offer, chosen.fieldKey, chosen.asCover);
	}}
/>

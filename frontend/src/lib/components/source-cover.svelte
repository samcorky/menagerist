<script lang="ts">
	import { untrack } from 'svelte';
	import { listItemSources, lookUpSourceRecord } from '$lib/api/client';
	import CoverPlaceholder from '$lib/components/cover-placeholder.svelte';
	import { enrichmentProviders } from '$lib/provider-labels';
	import { larger, linkedSources, pictureOf, type SourcePicture } from '$lib/source-picture';
	import { sourceLabel } from '$lib/source-pictures';

	// The cover of an item with no picture of its own: the picture of the record it is matched to,
	// shown live and credited to its source (#1082), or the type's icon when there is none, the
	// source is off or it cannot be reached. Adding a photo replaces it.
	let {
		nodeId,
		icon,
		colour,
		initial = null,
		onuploaded
	}: {
		nodeId: string;
		icon?: string | null;
		colour?: string | null;
		/**
		 * The picture the list the person came from already showed for this item. It is drawn at
		 * once, so opening the item does not flash an icon before the picture arrives; the lookups
		 * below replace it with the same picture, now with its credit link.
		 */
		initial?: { provider: string; url: string } | null;
		onuploaded?: () => void;
	} = $props();

	// The card's picture is drawn on the first render, with its source named as its key reads;
	// the lookups below give it the source's own name and a link, and swap in the larger one.
	let picture = $state<SourcePicture | null>(
		untrack(() =>
			initial ? { src: initial.url, credit: sourceLabel([], initial.provider), href: null } : null
		)
	);
	$effect(() => {
		const id = nodeId;
		const known = initial;
		let current = true;
		// Keep what the card showed until the lookups give the real one; otherwise start empty.
		if (!known) picture = null;
		// The card named its source as its key reads; the real name replaces it as soon as known.
		if (known) {
			void enrichmentProviders().then((providers) => {
				if (current && picture !== null && picture.href === null) {
					picture = { ...picture, credit: sourceLabel(providers, known.provider) };
				}
			});
		}
		void (async () => {
			const sources = await listItemSources({ path: { node_id: id } });
			for (const source of linkedSources(sources.data ?? [])) {
				if (!source.link) continue;
				const record = await lookUpSourceRecord({
					path: {
						provider: source.provider,
						kind: source.link.kind,
						external_id: source.link.external_id
					}
				});
				const found = record.data ? pictureOf(record.data) : null;
				if (found && current) {
					// The page shows it big, so it asks for the source's larger version.
					picture = { ...found, src: larger(found.src) };
					return;
				}
			}
		})();
		return () => (current = false);
	});
</script>

<CoverPlaceholder {nodeId} {icon} {colour} {picture} {onuploaded} />

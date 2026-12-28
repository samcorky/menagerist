<script lang="ts">
	import { goto } from '$app/navigation';
	import { untrack } from 'svelte';
	import { resolve } from '$app/paths';
	import { toast } from 'svelte-sonner';
	import { startEnrichmentRun } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { itemCount } from '$lib/bulk-actions';
	import { gatherIds, MOST_IN_A_RUN, type ReadIds } from '$lib/gather-ids';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';

	// Starting a run is the person's yes to every link it makes (#1108), so say what it will do.
	// With `enrich`, the run fills in items already linked instead, at once, and links nothing.
	let {
		open,
		enrich = false,
		ids = [],
		gather,
		onOpenChange,
		ondone = () => {}
	}: {
		open: boolean;
		/** Fill in the linked items at once, as Enrich does, instead of linking. */
		enrich?: boolean;
		/** The items to link, when the caller already knows them. */
		ids?: string[];
		/** Reads the items instead, a page at a time, once the dialog opens. */
		gather?: ReadIds;
		onOpenChange: (open: boolean) => void;
		ondone?: () => void;
	} = $props();

	let sending = $state(false);
	let fill = $state(false);
	let gathered = $state<{ ids: string[]; more: boolean } | null>(null);
	let unreadable = $state(false);
	const chosen = $derived(gather ? (gathered?.ids ?? null) : ids);
	const title = $derived(
		enrich
			? chosen === null
				? 'Enrich items'
				: `Enrich ${itemCount(chosen.length)}`
			: chosen === null
				? 'Link items to sources'
				: `Link ${itemCount(chosen.length)} to sources`
	);
	const kind = $derived(enrich ? 'enrich' : fill ? 'fill' : 'link');
	let seq = 0;

	$effect(() => {
		if (open && gather) untrack(() => void collect(gather));
	});

	async function collect(read: ReadIds) {
		const mine = ++seq;
		gathered = null;
		unreadable = false;
		try {
			const found = await gatherIds(read);
			if (mine === seq) gathered = found;
		} catch {
			if (mine === seq) unreadable = true;
		}
	}

	async function start() {
		if (sending || !chosen?.length) return;
		sending = true;
		const result = await startEnrichmentRun({
			body: { kind, item_ids: chosen }
		});
		sending = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		ondone();
		onOpenChange(false);
		void goto(resolve('/sources/runs/[id]', { id: result.data.id }));
	}
</script>

<ResponsiveDialog.Root {open} onOpenChange={(value) => !sending && onOpenChange(value)}>
	<ResponsiveDialog.Content {title} pinned>
		<div class="flex min-h-0 flex-1 flex-col">
			<ResponsiveDialog.Body class="space-y-3 px-1 text-sm">
				{#if enrich}
					<p>
						Each linked item is read again from its linked sources and its empty fields are filled
						in at once, as Enrich does on an item. Where a source holds another value than yours, it
						is left for you to review.
					</p>
					<p class="text-muted-foreground">
						It links nothing: items not linked yet are left alone and counted. It works in the
						background, and the whole run can be undone.
					</p>
				{:else}
					<p>
						Each item is linked to its type's other sources wherever a shared id gives exactly one
						record. Anything less certain is left for you to pick.
					</p>
					<p class="text-muted-foreground">
						It works in the background, changes no values on your items unless you apply what it
						finds, never replaces a link, and can be undone. An item needs a link already, or an
						ISBN, IMDb or Wikidata id in its fields.
					</p>
					<div class="flex items-start gap-2 pointer-coarse:min-h-11">
						<Checkbox id="bulk-fill" bind:checked={fill} class="mt-0.5" />
						<Label for="bulk-fill" class="flex flex-col items-start gap-0.5 text-sm font-normal">
							Also find details to fill in
							<span class="text-muted-foreground">
								Once linked, each item is read from its sources and the details they would fill in
								are listed. Nothing is written until you apply them.
							</span>
						</Label>
					</div>
				{/if}
				<div aria-live="polite" class="empty:hidden">
					{#if unreadable}
						<p class="text-destructive">The items couldn't be read just now.</p>
					{:else if chosen === null}
						<p class="text-muted-foreground">Counting the items…</p>
					{:else if chosen.length === 0}
						<p>There are no items here to {enrich ? 'enrich' : 'link'}.</p>
					{:else if gathered?.more}
						<p>
							Only the first {MOST_IN_A_RUN.toLocaleString('en-GB')} are {enrich
								? 'enriched'
								: 'linked'} in one run.
						</p>
					{/if}
				</div>
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => onOpenChange(false)}>Cancel</Button>
				<Button type="button" disabled={sending || !chosen?.length} onclick={() => void start()}>
					{sending
						? 'Starting…'
						: enrich
							? 'Start enriching'
							: fill
								? 'Start linking and filling'
								: 'Start linking'}
				</Button>
			</ResponsiveDialog.Footer>
		</div>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

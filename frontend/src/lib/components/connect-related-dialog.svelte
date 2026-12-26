<script lang="ts">
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { toast } from 'svelte-sonner';
	import {
		createEdges,
		getNode,
		listEdges,
		lookUpSourceRecord,
		updateEdgeType,
		type EdgeResponse,
		type NodeTypeResponse,
		type EdgeTypeResponse,
		type SourceRecordResponse
	} from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { parentsByType } from '$lib/connection-limits';
	import { createItemsFromRecords, madeItems } from '$lib/create-from-records';
	import { asApplied, fetchAllEdgeTypes } from '$lib/edge-types';
	import { detailField, detailValues, shownOnConnection, textFields } from '$lib/link-detail';
	import { readDetailField, withDetailField } from '$lib/schema-meta';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { readPages } from '$lib/paging';
	import { connectedTo, waysToConnect, type Way } from '$lib/record-connect';
	import {
		doneSummary,
		MOST_SHOWN,
		offersFor,
		startingTicks,
		type Offer
	} from '$lib/related-offers';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';

	// What a source links to an item's record, such as its cast or its authors, offered to be
	// connected to the item (#368): the ones that are the person's own items are ticked, the ones
	// they do not have can be ticked to be created, and nothing happens until they apply.
	let {
		open,
		itemId,
		provider,
		kind,
		externalId,
		onOpenChange,
		ondone
	}: {
		open: boolean;
		itemId: string;
		provider: string;
		kind: string;
		externalId: string;
		onOpenChange: (open: boolean) => void;
		ondone: () => void;
	} = $props();

	const id = $props.id();
	let view = $state<SourceRecordResponse | null>(null);
	let edgeTypes = $state<EdgeTypeResponse[]>([]);
	let itemTypes = $state<NodeTypeResponse[]>([]);
	let ownType = $state<string | null>(null);
	let connected = $state<ReadonlySet<string>>(new Set());
	let failure = $state<string | null>(null);
	let loading = $state(false);
	let sending = $state(false);
	// By group: the connection chosen, the type to create missing ones as, and what is shown.
	let wayFor = $state<Record<string, string>>({});
	let createAs = $state<Record<string, string>>({});
	// By group: whether the source's detail about each link is kept, and the field it goes in.
	let keepDetail = $state<Record<string, boolean>>({});
	let detailIn = $state<Record<string, string>>({});
	const ticked = new SvelteSet<string>();
	const opened = new SvelteSet<string>();
	let seq = 0;

	const parents = $derived(parentsByType(itemTypes));
	const groups = $derived(
		(view?.groups ?? []).map((group) => {
			const offers = offersFor(group.records, itemId, connected);
			const typeSlug = itemTypes.find((type) => type.id === group.type_ids[0])?.slug ?? null;
			const ways = waysToConnect(
				asApplied(edgeTypes),
				{ id: itemId, type: ownType },
				{ id: '', type: typeSlug },
				parents
			);
			const creatable = group.type_ids.flatMap((tid) => itemTypes.find((t) => t.id === tid) ?? []);
			const wayType = asApplied(edgeTypes).find(
				(type) => type.slug === (wayOf(group.key, ways)?.slug ?? '')
			) ?? { attributes_schema: null };
			const fields = textFields(wayType);
			const hasDetail = group.records.some((record) => record.link_detail);
			// A detail is kept either way, but the card only shows the fields its type highlights.
			// The connection type remembers the field chosen last time for this source.
			const saved = readDetailField(wayType.attributes_schema, provider);
			const field = detailField(fields, detailIn[group.key], saved);
			const unseen = field !== null && !shownOnConnection(wayType, field);
			return { group, offers, ways, creatable, fields, hasDetail, unseen, saved };
		})
	);

	$effect(() => {
		if (!open) return;
		void untrack(() => load());
	});

	async function load() {
		const mine = ++seq;
		loading = true;
		failure = null;
		view = null;
		ticked.clear();
		opened.clear();
		const [record, own, edges, types, kinds] = await Promise.all([
			lookUpSourceRecord({ path: { provider, kind, external_id: externalId } }),
			getNode({ path: { node_id: itemId } }),
			readPages<EdgeResponse>((after) =>
				listEdges({ query: { node_id: itemId, after, limit: 100 } })
			),
			fetchAllEdgeTypes(),
			fetchAllNodeTypes()
		]);
		if (mine !== seq) return;
		loading = false;
		if (!record.data || !own.data || !edges.ok || !types) {
			failure = "Couldn't read what the source links to this. Try again.";
			return;
		}
		view = record.data;
		ownType = own.data.type ?? null;
		edgeTypes = types;
		itemTypes = kinds ?? [];
		connected = connectedTo(edges.rows, itemId);
		const first: Record<string, string> = {};
		const made: Record<string, string> = {};
		const keep: Record<string, boolean> = {};
		for (const group of record.data.groups) {
			keep[group.key] = true;
			const offers = offersFor(group.records, itemId, connected);
			for (const key of startingTicks(offers)) ticked.add(`${group.key}:${key}`);
			made[group.key] = group.type_ids[0] ?? '';
			first[group.key] = '';
		}
		createAs = made;
		wayFor = first;
		keepDetail = keep;
		detailIn = {};
	}

	function wayOf(key: string, ways: Way[]): Way | null {
		return ways.find((way) => way.slug === wayFor[key]) ?? ways[0] ?? null;
	}

	function pending(key: string, offers: Offer[]): Offer[] {
		return offers.filter((offer) => ticked.has(`${key}:${offer.record.external_id}`));
	}

	const total = $derived(
		groups.reduce((sum, entry) => sum + pending(entry.group.key, entry.offers).length, 0)
	);

	function toggle(key: string, offer: Offer, on: boolean) {
		const name = `${key}:${offer.record.external_id}`;
		if (on) ticked.add(name);
		else ticked.delete(name);
	}

	/** Keep the field chosen on the connection type itself, so the next link of its kind knows. */
	async function rememberField(slug: string, key: string) {
		const own = edgeTypes.find((type) => type.slug === slug);
		if (!own) return;
		const saved = await updateEdgeType({
			path: { edge_type_id: own.id },
			body: { attributes_schema: withDetailField(own.attributes_schema ?? {}, provider, key) }
		});
		// Quiet: the connections are made either way, so only the memory is lost.
		if (saved.data) edgeTypes = edgeTypes.map((type) => (type.id === own.id ? saved.data : type));
	}

	async function apply() {
		if (sending || total === 0) return;
		sending = true;
		let connectedCount = 0;
		let createdCount = 0;
		const problems: string[] = [];
		for (const entry of groups) {
			const chosen = pending(entry.group.key, entry.offers);
			const way = wayOf(entry.group.key, entry.ways);
			if (chosen.length === 0) continue;
			if (!way) {
				problems.push(`No connection type joins ${entry.group.label.toLowerCase()}.`);
				continue;
			}
			const targets = chosen.flatMap((offer) => (offer.itemId ? [offer.itemId] : []));
			const entries = chosen.flatMap((offer) =>
				offer.itemId ? [{ itemId: offer.itemId, detail: offer.record.link_detail }] : []
			);
			const toCreate = chosen.filter((offer) => offer.state === 'missing');
			const typeSlug = itemTypes.find((t) => t.id === createAs[entry.group.key])?.slug;
			if (toCreate.length > 0 && typeSlug) {
				const outcomes = await createItemsFromRecords(
					toCreate.map((offer) => offer.record),
					provider,
					typeSlug
				);
				const made = madeItems(outcomes);
				createdCount += made.length;
				targets.push(...made.map((item) => item.id));
				for (const outcome of outcomes) {
					if (outcome.status !== 'failed')
						entries.push({ itemId: outcome.item.id, detail: outcome.candidate.link_detail });
				}
			}
			if (targets.length === 0) continue;
			const field = keepDetail[entry.group.key]
				? detailField(entry.fields, detailIn[entry.group.key], entry.saved)
				: null;
			const result = await createEdges({
				body: {
					source_id: itemId,
					target_ids: targets,
					type: way.slug,
					reverse: way.sourceId !== itemId,
					attributes_by_target: field ? detailValues(entries, field) : undefined
				}
			});
			if (result.error || !result.data) {
				problems.push(
					result.response ? errorMessage(result.error) : networkAwareError(result).title
				);
				continue;
			}
			connectedCount += result.data.created.length + result.data.skipped.length;
			if (field && entry.fields.length > 1 && field !== entry.saved)
				await rememberField(way.slug, field);
		}
		sending = false;
		if (problems.length > 0)
			toast.error("Couldn't connect all of them", { description: problems[0] });
		if (connectedCount > 0 || createdCount > 0) {
			toast.success(doneSummary(connectedCount, createdCount));
			ondone();
		}
		if (problems.length === 0) onOpenChange(false);
		else void load();
	}
</script>

<ResponsiveDialog.Root {open} onOpenChange={(value) => !sending && onOpenChange(value)}>
	<ResponsiveDialog.Content title="Connect what {view?.record.title ?? 'the source'} links" pinned>
		<ResponsiveDialog.Body class="space-y-5">
			{#if loading}
				<p class="text-sm text-muted-foreground">Asking the source…</p>
			{:else if failure}
				<p class="text-sm text-muted-foreground">{failure}</p>
			{:else if groups.length === 0}
				<p class="text-sm text-muted-foreground">The source doesn't link anything to this.</p>
			{/if}
			{#each groups as { group, offers, ways, creatable, fields, hasDetail, unseen, saved } (group.key)}
				{const shown = $derived(opened.has(group.key) ? offers : offers.slice(0, MOST_SHOWN))}
				<section aria-label={group.label} class="space-y-2">
					<div class="flex flex-wrap items-center justify-between gap-2">
						<h3 class="font-medium">{group.label}</h3>
						{#if ways.length > 1}
							<NativeSelect.Root
								aria-label="How {group.label} connect"
								bind:value={wayFor[group.key]}
								class="w-auto"
							>
								{#each ways as way (way.slug)}
									<NativeSelect.Option value={way.slug}>{way.label}</NativeSelect.Option>
								{/each}
							</NativeSelect.Root>
						{:else if ways.length === 1}
							<p class="text-sm text-muted-foreground">{ways[0].label}</p>
						{:else}
							<p class="text-sm text-muted-foreground">No connection type joins these yet.</p>
						{/if}
					</div>
					<ul class="divide-y rounded-md border">
						{#each shown as offer (offer.record.external_id)}
							{const name = $derived(`${id}-${group.key}-${offer.record.external_id}`)}
							<li class="flex items-center gap-3 px-3 py-2 pointer-coarse:min-h-11">
								<Checkbox
									id={name}
									checked={ticked.has(`${group.key}:${offer.record.external_id}`)}
									disabled={ways.length === 0 ||
										offer.state === 'connected' ||
										offer.state === 'unclear' ||
										(offer.state === 'missing' && creatable.length === 0)}
									aria-label="{offer.state === 'missing' ? 'Create and connect' : 'Connect'} {offer
										.record.title}"
									onCheckedChange={(on) => toggle(group.key, offer, on === true)}
								/>
								<label for={name} class="min-w-0 flex-1 text-sm">
									<span class="block truncate">{offer.record.title}</span>
									{#if offer.record.details[0]}
										<span class="block truncate text-xs text-muted-foreground">
											{offer.record.details[0]}
										</span>
									{/if}
								</label>
								<span class="shrink-0 text-xs text-muted-foreground">
									{offer.state === 'connected'
										? 'Connected'
										: offer.state === 'yours'
											? 'Yours'
											: offer.state === 'unclear'
												? 'Two copies'
												: creatable.length > 0
													? 'Create'
													: "Don't have"}
								</span>
							</li>
						{/each}
					</ul>
					{#if offers.length > MOST_SHOWN && !opened.has(group.key)}
						<Button variant="outline" size="sm" onclick={() => opened.add(group.key)}>
							Show all {offers.length}
						</Button>
					{/if}
					{#if group.total && group.total > group.records.length}
						<p class="text-xs text-muted-foreground">
							Showing the first {group.records.length} of {group.total}.
						</p>
					{/if}
					{#if hasDetail && fields.length > 0}
						<div class="flex flex-wrap items-center gap-2 text-sm">
							<Checkbox
								id="{id}-{group.key}-keep"
								checked={keepDetail[group.key]}
								onCheckedChange={(on) => (keepDetail[group.key] = on === true)}
							/>
							<label for="{id}-{group.key}-keep">Keep what the source says about each in</label>
							{#if fields.length === 1}
								<span class="font-medium">{fields[0].title}</span>
							{:else}
								<NativeSelect.Root
									aria-label="Field for what the source says about {group.label}"
									value={detailIn[group.key] ?? saved ?? ''}
									onchange={(e) => (detailIn[group.key] = e.currentTarget.value)}
									class="w-auto"
								>
									<NativeSelect.Option value="">Choose a field</NativeSelect.Option>
									{#each fields as field (field.key)}
										<NativeSelect.Option value={field.key}>{field.title}</NativeSelect.Option>
									{/each}
								</NativeSelect.Root>
							{/if}
						</div>
						{#if fields.length > 1 && keepDetail[group.key]}
							<p class="text-xs text-muted-foreground">
								The field is remembered for this connection type and source.
							</p>
						{/if}
						{#if unseen && keepDetail[group.key]}
							<p class="text-xs text-muted-foreground">
								It is kept, but the connection only shows it once the connection type highlights
								that field.
							</p>
						{/if}
					{/if}
					{#if creatable.length > 1 && offers.some((o) => o.state === 'missing')}
						<div class="flex items-center gap-2 text-sm">
							<label for="{id}-{group.key}-as">Create as</label>
							<NativeSelect.Root
								id="{id}-{group.key}-as"
								bind:value={createAs[group.key]}
								class="w-auto"
							>
								{#each creatable as type (type.id)}
									<NativeSelect.Option value={type.id}>{type.label}</NativeSelect.Option>
								{/each}
							</NativeSelect.Root>
						</div>
					{/if}
				</section>
			{/each}
		</ResponsiveDialog.Body>
		<ResponsiveDialog.Footer>
			<Button variant="outline" onclick={() => onOpenChange(false)} disabled={sending}>
				Cancel
			</Button>
			<Button onclick={apply} disabled={total === 0 || sending}>
				{sending ? 'Connecting…' : total > 0 ? `Connect (${total})` : 'Connect'}
			</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

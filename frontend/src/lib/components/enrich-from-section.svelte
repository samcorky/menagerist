<script lang="ts">
	import { ChevronDown, ChevronUp, X } from '@lucide/svelte';
	import type { EnrichmentProviderResponse } from '$lib/api/client';
	import IconButton from '$lib/components/icon-button.svelte';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import SourceMappings from '$lib/components/source-mappings.svelte';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import {
		addSource,
		availableProviders,
		kindChoices,
		moveSource,
		removeSource,
		setKind,
		showSection,
		type SourceRow
	} from '$lib/enrich-from';
	import { preferredFor, preferSource, sharedTargets, sourcesFor } from '$lib/field-order';
	import { forgetMapping, setMapping, type MappingTarget } from '$lib/saved-mappings';

	// The "Enrich from" part of the item type editor: which outside sources fill in this type's
	// items, and the kind of record each searches (a Movie type picks "Movies", an Actor type
	// "People"). Only sources an administrator has turned on can be added; one already chosen that
	// has since been turned off stays listed, so the choice is not lost.
	let {
		rows = $bindable([] as SourceRow[]),
		providers,
		names,
		targets,
		inheritsFrom = null,
		showPicture = true,
		onshowpicturechange
	}: {
		/** What is chosen for the type. */
		rows?: SourceRow[];
		/** The sources an administrator has turned on. */
		providers: EnrichmentProviderResponse[];
		/** What each chosen source is called, for those that are off and so not in `providers`. */
		names: Record<string, string>;
		/** The fields a saved mapping can point at. */
		targets: readonly MappingTarget[];
		/** The parent type's name, when this type is a subtype that has chosen no source. */
		inheritsFrom?: string | null;
		/** Whether cards show a source's picture for an item with no cover of its own. */
		showPicture?: boolean;
		/** Called with the new choice; the type's schema holds it. */
		onshowpicturechange?: (show: boolean) => void;
	} = $props();

	const id = $props.id();
	const offered = $derived(availableProviders(providers, rows));
	const providerOf = (key: string) => providers.find((p) => p.key === key);
	const nameOf = (key: string) => providerOf(key)?.label ?? names[key] ?? key;
	const shared = $derived(sharedTargets(rows));
	const labelOf = (key: string) => targets.find((t) => t.key === key)?.label ?? key;
</script>

{#if showSection(providers, rows)}
	<div class="space-y-1.5" data-testid="enrich-from">
		<Label for="{id}-add">Enrich from</Label>
		{#if rows.length > 0}
			<ul class="divide-y rounded-xl border">
				{#each rows as row, index (row.provider)}
					<li class="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
						<span class="min-w-32 flex-1 truncate font-medium">
							{#if rows.length > 1}<span class="mr-1.5 text-muted-foreground tabular-nums">
									{index + 1}.
								</span>{/if}{nameOf(row.provider)}
						</span>
						{#if row.enabled}
							<NativeSelect.Root
								id="{id}-kind-{row.provider}"
								class="w-40"
								aria-label="Kind of record to search at {nameOf(row.provider)}"
								value={row.kind}
								onchange={(e) => (rows = setKind(rows, row.provider, e.currentTarget.value))}
							>
								{#each kindChoices(providerOf(row.provider), row.kind) as kind (kind.key)}
									<NativeSelect.Option value={kind.key}>{kind.label}</NativeSelect.Option>
								{/each}
							</NativeSelect.Root>
						{:else}
							<span class="text-xs text-muted-foreground">Turned off. Ask your administrator.</span>
						{/if}
						{#if rows.length > 1}
							<IconButton
								labelOnTouch={false}
								label="Move {nameOf(row.provider)} up"
								disabled={index === 0}
								onclick={() => (rows = moveSource(rows, row.provider, -1))}
							>
								<ChevronUp />
							</IconButton>
							<IconButton
								labelOnTouch={false}
								label="Move {nameOf(row.provider)} down"
								disabled={index === rows.length - 1}
								onclick={() => (rows = moveSource(rows, row.provider, 1))}
							>
								<ChevronDown />
							</IconButton>
						{/if}
						<IconButton
							labelOnTouch={false}
							label="Remove {nameOf(row.provider)}"
							onclick={() => (rows = removeSource(rows, row.provider))}
						>
							<X />
						</IconButton>
						{#if Object.keys(row.mapping).length > 0}
							<SourceMappings
								sourceName={nameOf(row.provider)}
								mapping={row.mapping}
								{targets}
								onchange={(field, target) => (rows = setMapping(rows, row.provider, field, target))}
								onforget={(field) => (rows = forgetMapping(rows, row.provider, field))}
							/>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
		{#if shared.length > 0}
			<div class="space-y-1.5 rounded-xl border px-3 py-2" data-testid="field-order">
				<p class="text-sm font-medium">Where these fields come from</p>
				<p class="text-xs text-muted-foreground">
					More than one source gives these. The first source in the list wins unless you choose one.
				</p>
				<ul class="space-y-1.5">
					{#each shared as target (target)}
						<li class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
							<span class="min-w-32 flex-1 truncate">{labelOf(target)}</span>
							<NativeSelect.Root
								class="w-48"
								aria-label="Preferred source for {labelOf(target)}"
								value={preferredFor(rows, target)}
								onchange={(e) => (rows = preferSource(rows, target, e.currentTarget.value))}
							>
								<NativeSelect.Option value="">First in the list</NativeSelect.Option>
								{#each sourcesFor(rows, target) as source (source.provider)}
									<NativeSelect.Option value={source.provider}>
										{nameOf(source.provider)}
									</NativeSelect.Option>
								{/each}
							</NativeSelect.Root>
						</li>
					{/each}
				</ul>
			</div>
		{/if}
		{#if offered.length > 0}
			<NativeSelect.Root
				id="{id}-add"
				class="w-full sm:max-w-sm"
				aria-describedby="{id}-hint"
				value=""
				onchange={(e) => {
					const chosen = offered.find((p) => p.key === e.currentTarget.value);
					if (chosen) rows = addSource(rows, chosen);
					e.currentTarget.value = '';
				}}
			>
				<NativeSelect.Option value="">Add a source…</NativeSelect.Option>
				{#each offered as provider (provider.key)}
					<NativeSelect.Option value={provider.key}>{provider.label}</NativeSelect.Option>
				{/each}
			</NativeSelect.Root>
		{/if}
		{#if (rows.length > 0 || inheritsFrom) && onshowpicturechange}
			<div class="flex items-start gap-2 pt-1 text-sm" data-testid="show-source-picture">
				<Checkbox
					id="{id}-picture"
					class="mt-0.5"
					checked={showPicture}
					onCheckedChange={(on) => onshowpicturechange(on === true)}
				/>
				<div class="space-y-0.5">
					<label for="{id}-picture" class="font-medium">
						Show a source's picture when an item has no cover
					</label>
					<p class="text-xs text-muted-foreground">
						Cards and the item page show it live, credited to its source. It is not kept.
					</p>
				</div>
			</div>
		{/if}
		<p id="{id}-hint" class="text-xs text-muted-foreground">
			{#if rows.length === 0 && inheritsFrom}
				Uses {inheritsFrom}'s sources until you choose some here.
			{:else}
				Items of this type can be matched to a record from each source. A type can use more than
				one: the first is used first, and where two give the same field its value wins.
			{/if}
		</p>
	</div>
{/if}

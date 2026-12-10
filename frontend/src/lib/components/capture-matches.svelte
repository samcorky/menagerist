<script lang="ts">
	import { matchDetail, type CaptureMatch } from '$lib/capture-matches';
	import type { CaptureMatcher } from '$lib/capture-matcher.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';

	// What a scanned code or a typed name found at the sources: one record for a code in a chosen
	// type is used straight away, with a line saying where it came from; otherwise the records are
	// listed to choose from; none shows nothing.
	let {
		matcher,
		onuse,
		onundo,
		typeName
	}: {
		matcher: CaptureMatcher;
		/** A record was used, by the person or for them. */
		onuse: (match: CaptureMatch) => void;
		onundo: (match: CaptureMatch) => void;
		/** The type choosing this record would set, while the item has none. */
		typeName?: (match: CaptureMatch) => string | undefined;
	} = $props();

	let changing = $state(false);
	const listing = $derived(matcher.matches.length > 0 && (matcher.chosen === null || changing));

	function use(match: CaptureMatch) {
		changing = false;
		matcher.choose(match);
		onuse(match);
	}
</script>

{#if matcher.loading}
	<p role="status" class="flex items-center gap-2 text-sm text-muted-foreground">
		<Spinner class="size-3.5" />
		Looking for this {matcher.byCode ? 'code' : 'name'} at your sources…
	</p>
{:else if listing}
	<div class="space-y-2 rounded-lg border border-border p-3" role="group" aria-label="Matches">
		<p class="text-xs text-muted-foreground">Matches at your sources</p>
		<ul class="divide-y divide-border">
			{#each matcher.matches as match (`${match.provider}:${match.record.external_id}`)}
				<li class="flex items-center justify-between gap-3 py-2">
					<div class="min-w-0">
						<p class="truncate text-sm">{match.record.title}</p>
						<p class="truncate text-xs text-muted-foreground">
							{match.providerLabel}{matchDetail(match) ? ` · ${matchDetail(match)}` : ''}
							{#if typeName?.(match)}
								· adds as {typeName(match)}{/if}
						</p>
					</div>
					<Button
						variant="outline"
						size="sm"
						class="shrink-0 pointer-coarse:h-11"
						aria-label="Use {match.record.title} from {match.providerLabel}"
						onclick={() => use(match)}
					>
						Use
					</Button>
				</li>
			{/each}
		</ul>
		{#if matcher.chosen}
			<Button
				variant="ghost"
				size="sm"
				class="pointer-coarse:h-11"
				onclick={() => (changing = false)}
			>
				Keep {matcher.chosen.record.title}
			</Button>
		{/if}
	</div>
{:else if matcher.chosen}
	{@const match = matcher.chosen}
	<div class="space-y-1 rounded-lg border border-border p-3" role="status">
		<div class="flex items-start justify-between gap-2">
			<div class="min-w-0">
				<p class="text-xs text-muted-foreground">
					{matcher.automatic ? 'Filled' : 'Matched'} from {match.providerLabel}
				</p>
				<p class="truncate text-sm">{match.record.title}</p>
				{#if matchDetail(match)}
					<p class="truncate text-xs text-muted-foreground">{matchDetail(match)}</p>
				{/if}
			</div>
			<div class="flex shrink-0 items-center gap-1">
				{#if matcher.matches.length > 1}
					<Button
						variant="ghost"
						size="sm"
						class="pointer-coarse:h-11"
						onclick={() => (changing = true)}
					>
						Change
					</Button>
				{/if}
				<Button
					variant="ghost"
					size="sm"
					class="pointer-coarse:h-11"
					onclick={() => {
						matcher.choose(null);
						onundo(match);
					}}
				>
					Undo
				</Button>
			</div>
		</div>
		<p class="text-xs text-muted-foreground">
			The rest is filled in from it when the item is saved.
		</p>
	</div>
{/if}

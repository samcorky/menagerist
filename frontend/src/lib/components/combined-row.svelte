<script lang="ts">
	import type { CombinedRowResponse } from '$lib/api/client';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { canPick, offerText, outcomeWords, shownValue } from '$lib/combined-review';
	import { statusWords, valueText } from '$lib/review';

	// One item field across the sources: whether to fill it, what the item holds, what would be
	// written and, where the sources differ, whose value to take.
	let {
		row,
		label,
		sources,
		ticked,
		pick,
		ontick,
		onpick,
		ondrop
	}: {
		row: CombinedRowResponse;
		/** The item field's name. */
		label: string;
		/** The name of each source, by key. */
		sources: Record<string, string>;
		ticked: boolean;
		/** The source whose value is taken; null for a combined list. */
		pick: string | null;
		ontick: (on: boolean) => void;
		onpick: (provider: string | null) => void;
		/** Given for a field proposed in this review: stop proposing it. */
		ondrop?: () => void;
	} = $props();

	const id = $props.id();
	const now = $derived(valueText(row.current));
	const incoming = $derived(valueText(shownValue(row, pick)));
</script>

<li class="flex gap-3 px-3 py-3" data-testid="combined-row">
	<Checkbox
		checked={ticked}
		disabled={row.status === 'same'}
		aria-label="Use {label}"
		onCheckedChange={(on) => ontick(on === true)}
		class="mt-0.5"
	/>
	<div class="grid min-w-0 flex-1 gap-x-4 gap-y-2 md:grid-cols-[10rem_1fr_1fr]">
		<div class="min-w-0">
			<p class="text-sm font-medium break-words">{label}</p>
			<p class="text-xs text-muted-foreground">{outcomeWords(row, sources)}</p>
			{#if ondrop}
				<p class="text-xs text-muted-foreground">New field on this item</p>
				<Button
					type="button"
					variant="link"
					size="sm"
					class="h-auto p-0 text-xs pointer-coarse:min-h-11"
					onclick={ondrop}
				>
					Don't add {label}
				</Button>
			{/if}
			{#if row.status !== 'new'}
				<p class="text-xs text-muted-foreground">{statusWords(row.status)}</p>
			{/if}
		</div>
		<div class="min-w-0 text-sm">
			<p class="text-xs text-muted-foreground">Current</p>
			{#if now}
				<p class="max-h-40 overflow-y-auto break-words whitespace-pre-line">{now}</p>
			{:else}
				<p class="text-muted-foreground">Empty</p>
			{/if}
		</div>
		<div class="min-w-0 space-y-1 text-sm">
			<p class="text-xs text-muted-foreground">New</p>
			<p class="max-h-40 overflow-y-auto break-words whitespace-pre-line">{incoming}</p>
			{#if canPick(row)}
				<label class="sr-only" for="{id}-source">Whose {label}</label>
				<NativeSelect.Root
					id="{id}-source"
					class="w-full"
					value={pick ?? ''}
					onchange={(e) => onpick(e.currentTarget.value || null)}
				>
					{#if row.combined}
						<NativeSelect.Option value="">Combined</NativeSelect.Option>
					{/if}
					{#each row.offers as offer (offer.provider)}
						<NativeSelect.Option value={offer.provider}>
							{sources[offer.provider] ?? offer.provider}: {offerText(offer.value, valueText)}
						</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
			{/if}
		</div>
	</div>
</li>

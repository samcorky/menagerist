<script lang="ts">
	import { untrack } from 'svelte';
	import LocateFixed from '@lucide/svelte/icons/locate-fixed';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import { currentPosition } from './device';
	import { isShortMapLink, positionParts } from './parse';

	let {
		value,
		onChange,
		ariaLabel,
		prop: _prop
	}: {
		value: unknown;
		onChange: (v: unknown) => void;
		ariaLabel: string;
		prop: JsonSchemaProperty;
	} = $props();

	let current = $derived(
		typeof value === 'object' && value !== null && !Array.isArray(value)
			? (value as Record<string, string>)
			: {}
	);

	function asText({ lat, lon }: Record<string, string>): string {
		return lon ? `${lat ?? ''}, ${lon}` : (lat ?? '');
	}

	let draft = $state(untrack(() => asText(current)));
	let locating = $state(false);
	let problem = $state('');

	// Re-sync only when the value holds a position the box does not already say.
	$effect(() => {
		const { lat, lon } = current;
		const said = positionParts(untrack(() => draft));
		if (said.lat !== lat || said.lon !== lon) draft = asText(untrack(() => current));
	});

	function emit(parts: Record<string, string>, label: string) {
		onChange(label ? { ...parts, label } : parts);
	}

	function typed(text: string) {
		draft = text;
		problem = '';
		emit(positionParts(text), current.label ?? '');
	}

	function relabelled(label: string) {
		const { label: _, ...position } = current;
		emit(position, label);
	}

	/** On leaving the box, show the point that was read from it. */
	function settle() {
		const parts = positionParts(draft);
		if (parts.lon) draft = asText(parts);
	}

	async function locate() {
		locating = true;
		problem = '';
		const found = await currentPosition();
		locating = false;
		if (typeof found === 'string') {
			problem = found;
			return;
		}
		const parts = positionParts(`geo:${found.lat},${found.lon};u=${found.accuracy ?? 0}`);
		draft = asText(parts);
		emit(parts, current.label ?? '');
	}

	const hint = $derived.by(() => {
		if (problem) return problem;
		if (isShortMapLink(draft)) {
			return 'Short links hold no position. Open it, then copy the address from the browser.';
		}
		if (current.label && !draft)
			return 'Addresses cannot be looked up yet, so add the position too.';
		return '';
	});
</script>

<div class="flex min-w-0 flex-1 flex-col gap-2">
	<div class="flex flex-wrap gap-2">
		<Input
			value={draft}
			oninput={(e) => typed((e.target as HTMLInputElement).value)}
			onblur={settle}
			class="min-w-48 flex-1"
			placeholder="Map link or 51.5074, -0.1278"
			aria-label="{ariaLabel} position"
		/>
		<Button
			type="button"
			variant="outline"
			class="pointer-coarse:h-11"
			disabled={locating}
			onclick={locate}
		>
			<LocateFixed aria-hidden="true" />
			{locating ? 'Finding you…' : 'Use my position'}
		</Button>
	</div>
	<Input
		value={current.label ?? ''}
		oninput={(e) => relabelled((e.target as HTMLInputElement).value)}
		placeholder="Place name or address (optional)"
		aria-label="{ariaLabel} place"
	/>
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{hint}</p>
</div>

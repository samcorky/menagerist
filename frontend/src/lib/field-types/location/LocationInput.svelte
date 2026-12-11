<script lang="ts">
	import MapPin from '@lucide/svelte/icons/map-pin';
	import X from '@lucide/svelte/icons/x';
	import { Button } from '$lib/components/ui/button/index.js';
	import type { JsonSchemaProperty } from '$lib/schema-types';
	import type { ChosenPlace } from './chosen-place';
	import PlacePickerDialog from './PlacePickerDialog.svelte';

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
			? (value as Partial<ChosenPlace>)
			: {}
	);
	// Shown as it is held, so a position that cannot be read is seen rather than hidden.
	const position = $derived(
		[current.lat, current.lon].filter((part) => part !== undefined && part !== '').join(', ')
	);
	const set = $derived(Boolean(position || current.label));

	let choosing = $state(false);
</script>

<div class="flex min-w-0 flex-1 flex-wrap items-center gap-2">
	<div class="min-w-40 flex-1 text-sm">
		{#if set}
			<p class="wrap-break-word">{current.label || position}</p>
			{#if current.label}
				<p class="text-xs text-muted-foreground">{position || 'No position yet'}</p>
			{/if}
		{:else}
			<p class="text-muted-foreground">No place set</p>
		{/if}
	</div>
	<Button
		type="button"
		variant="outline"
		class="pointer-coarse:h-11"
		aria-label="{set ? 'Change' : 'Choose'} {ariaLabel}"
		onclick={() => (choosing = true)}
	>
		<MapPin aria-hidden="true" />
		{set ? 'Change' : 'Choose place'}
	</Button>
	{#if set}
		<Button
			type="button"
			variant="ghost"
			size="icon"
			class="pointer-coarse:size-11"
			aria-label="Remove {ariaLabel}"
			onclick={() => onChange({})}
		>
			<X aria-hidden="true" />
		</Button>
	{/if}
</div>
<PlacePickerDialog
	bind:open={choosing}
	title="Choose {ariaLabel}"
	value={current as ChosenPlace}
	onuse={onChange}
/>

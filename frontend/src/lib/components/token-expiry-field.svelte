<script lang="ts">
	import { TriangleAlert } from '@lucide/svelte';
	import { expiryChoices, NEVER, type TokenLifetimes } from '$lib/api-tokens';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { NativeSelect, NativeSelectOption } from '$lib/components/ui/native-select/index.js';

	// How long a new or regenerated token lasts, from what the server allows; choosing Never
	// says what that means.
	let {
		id,
		lifetimes,
		disabled = false,
		value = $bindable()
	}: { id: string; lifetimes: TokenLifetimes | null; disabled?: boolean; value: string } = $props();

	const choices = $derived(expiryChoices(lifetimes));
</script>

<div class="space-y-1.5">
	<Label for={id}>Expires after</Label>
	<NativeSelect {id} class="w-full pointer-coarse:[&_select]:h-11" {disabled} bind:value>
		{#each choices as choice (choice.value)}
			<NativeSelectOption value={choice.value}>{choice.label}</NativeSelectOption>
		{/each}
	</NativeSelect>
</div>
{#if value === NEVER}
	<Alert.Root>
		<TriangleAlert />
		<Alert.Description>
			A token that never expires works until you revoke it. Keep it secret, give it only what it
			needs (a Metrics only token suits Prometheus), and revoke it when it's no longer used.
		</Alert.Description>
	</Alert.Root>
{/if}

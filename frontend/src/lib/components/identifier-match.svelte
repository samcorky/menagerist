<script lang="ts">
	import { resolve } from '$app/paths';
	import type { NodeResponse } from '$lib/api/client';
	import { findByIdentifier, identifyingFields } from '$lib/identifier';
	import type { AttributesSchema } from '$lib/schema-types';

	// A warning, never a block: it looks only within the chosen type, at the fields the type marks
	// as identifying, and says which one matched.
	let {
		type,
		typeLabel,
		schema,
		attributes,
		onopen
	}: {
		/** The chosen item type's slug; nothing is checked without one. */
		type: string | null;
		typeLabel: string;
		schema: AttributesSchema | null;
		/** What the person has typed so far, by field key. */
		attributes: Record<string, unknown>;
		/** The link was followed, so a dialog around this can close. */
		onopen?: () => void;
	} = $props();

	let found = $state<{ item: NodeResponse; label: string; value: string } | null>(null);
	const fields = $derived(identifyingFields(schema));
	const asked = $derived(
		fields
			.map((field) => ({ ...field, value: String(attributes[field.key] ?? '').trim() }))
			.filter((field) => field.value !== '')
	);

	$effect(() => {
		const slug = type;
		const wanted = asked;
		found = null;
		if (!slug || wanted.length === 0) return;
		let current = true;
		const timer = setTimeout(async () => {
			for (const field of wanted) {
				const item = await findByIdentifier(slug, field.key, field.value);
				if (!current) return;
				if (item) {
					found = { item, label: field.label, value: field.value };
					return;
				}
			}
		}, 400);
		return () => {
			current = false;
			clearTimeout(timer);
		};
	});
</script>

<div aria-live="polite" class="text-sm empty:hidden">
	{#if found}
		<p class="break-words">
			You may already own this: a {typeLabel} with the same {found.label} (“{found.value}”) is
			called “{found.item.name}”.
			<a
				href={resolve('/items/[id]', { id: found.item.id })}
				class="font-medium underline underline-offset-4 pointer-coarse:inline-block pointer-coarse:py-2"
				onclick={() => onopen?.()}
			>
				Open it
			</a>
		</p>
	{/if}
</div>

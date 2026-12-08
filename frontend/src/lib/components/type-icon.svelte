<script lang="ts">
	import { Icon as LucideIcon, Package } from '@lucide/svelte';
	import { TYPE_ICONS } from '$lib/type-icons';
	import { isIconName, loadAllIcons, rememberNeedingAllIcons, type IconData } from '$lib/all-icons';
	import { colourClasses, isKnownIcon } from '$lib/type-appearance';
	import { cn } from '$lib/utils.js';

	// An item type's icon in its colour. A type with no icon, or one this version cannot draw,
	// shows the generic package icon, so a cover-less item and an untyped one still look right.
	// A curated icon is drawn at once; any other Lucide icon shows the generic one until the
	// full set (a separate chunk, fetched once) arrives.
	let {
		icon,
		colour,
		boxed = false,
		class: className
	}: {
		icon?: string | null;
		colour?: string | null;
		/** Sits on a tinted square, as a tile placeholder or a list marker. */
		boxed?: boolean;
		class?: string;
	} = $props();

	const Icon = $derived(isKnownIcon(icon) ? TYPE_ICONS[icon] : Package);
	let drawing = $state<IconData | null>(null);

	$effect(() => {
		const name = icon;
		drawing = null;
		if (!name || isKnownIcon(name) || !isIconName(name)) return;
		let current = true;
		rememberNeedingAllIcons();
		loadAllIcons().then(
			(all) => {
				if (current) drawing = all[name] ?? null;
			},
			() => {} // Offline: the generic icon stays.
		);
		return () => (current = false);
	});
	const classes = $derived(colourClasses(colour));
</script>

<span
	aria-hidden="true"
	data-slot="type-icon"
	data-icon={icon ?? ''}
	data-colour={colour ?? ''}
	data-boxed={boxed ? '' : undefined}
	class={cn(
		'inline-flex shrink-0 items-center justify-center',
		classes.text,
		boxed && ['rounded-lg', classes.background],
		className
	)}
>
	{#if drawing}
		<LucideIcon icon={drawing} class="size-[1em]" />
	{:else}
		<Icon class="size-[1em]" />
	{/if}
</span>

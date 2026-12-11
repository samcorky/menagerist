<script lang="ts">
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import type { ChosenPlace } from './chosen-place';
	import PlacePicker from './PlacePicker.svelte';

	let {
		open = $bindable(false),
		title,
		value,
		named = true,
		onuse
	}: {
		open?: boolean;
		title: string;
		value: ChosenPlace | null;
		named?: boolean;
		onuse: (place: ChosenPlace) => void;
	} = $props();
</script>

<ResponsiveDialog.Root bind:open>
	<ResponsiveDialog.Content {title} size="lg" pinned>
		<PlacePicker
			{value}
			{named}
			oncancel={() => (open = false)}
			onuse={(place) => {
				open = false;
				onuse(place);
			}}
		/>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>

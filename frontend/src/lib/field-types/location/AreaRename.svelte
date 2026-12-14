<script lang="ts">
	import { untrack } from 'svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { savedAreas } from '$lib/saved-areas.svelte';

	// What is in the renaming dialog. It is made afresh each time the dialog opens.
	let {
		id,
		current,
		ondone
	}: {
		id: string;
		current: string;
		ondone: () => void;
	} = $props();

	let name = $state(untrack(() => current));
	let status = $state('');
	let saving = $state(false);

	async function save() {
		if (!name.trim() || saving) return;
		saving = true;
		status = '';
		const why = await savedAreas.rename(id, name.trim());
		saving = false;
		if (why) status = why;
		else ondone();
	}
</script>

<ResponsiveDialog.Body class="mt-4 flex flex-col gap-1.5">
	<Label for="area-new-name">Name</Label>
	<Input
		id="area-new-name"
		maxlength={200}
		bind:value={name}
		onkeydown={(e) => {
			if (e.key !== 'Enter') return;
			e.preventDefault();
			void save();
		}}
	/>
	<p class="text-xs text-muted-foreground empty:hidden" role="status">{status}</p>
</ResponsiveDialog.Body>
<ResponsiveDialog.Footer>
	<Button type="button" variant="outline" onclick={ondone}>Cancel</Button>
	<Button type="button" disabled={!name.trim() || saving} onclick={save}>
		{saving ? 'Saving…' : 'Rename'}
	</Button>
</ResponsiveDialog.Footer>

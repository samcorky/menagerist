<script lang="ts">
	// Stands in for the bits-ui checkbox, which cannot be server-rendered in tests.
	let { id, checked = false }: { id?: string; checked?: boolean } = $props();
</script>

<input type="checkbox" {id} {checked} />

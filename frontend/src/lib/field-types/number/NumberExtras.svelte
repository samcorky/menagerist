<script lang="ts">
	import ProgressAgainstField from '$lib/components/progress-against-field.svelte';
	import type { EditorField } from '$lib/schema-types';

	let { field, onChange }: { field: EditorField; onChange: (f: EditorField) => void } = $props();
</script>

<ProgressAgainstField {field} {onChange} />

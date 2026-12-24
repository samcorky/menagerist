<script lang="ts">
	import type { JsonSchemaProperty } from '$lib/json-schema';

	let { value, prop: _prop }: { value: unknown; prop: JsonSchemaProperty } = $props();
</script>

<span>{typeof value === 'string' ? value : ''}</span>

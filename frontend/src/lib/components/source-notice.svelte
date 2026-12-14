<script lang="ts">
	import type { DataNoticeResponse } from '$lib/api/client';

	// The line a source's terms ask to have directly beside its data, linking to the page the
	// data came from (Discogs').
	let { notice }: { notice: DataNoticeResponse } = $props();
</script>

<!-- eslint-disable svelte/no-navigation-without-resolve -- the source's own site -->
<a
	href={notice.url}
	target="_blank"
	rel="noopener noreferrer"
	class="inline-flex items-center text-xs text-muted-foreground underline decoration-muted-foreground/60 underline-offset-4 hover:text-foreground pointer-coarse:min-h-11"
	data-testid="source-notice"
>
	{notice.text}
</a>

<script lang="ts">
	import { onMount } from 'svelte';
	import { ExternalLink } from '@lucide/svelte';
	import {
		getAbout,
		listEnrichmentProviders,
		type AboutResponse,
		type EnrichmentProviderResponse
	} from '$lib/api/client';
	import BackButton from '$lib/components/back-button.svelte';
	import Page from '$lib/components/page.svelte';
	import { resolve } from '$app/paths';
	import { creditsFor, productName } from '$lib/about';

	// What this install is and where its source lives, and the credit each outside source asks
	// for while it is turned on. A source that is off is not used, so it is not credited.
	let about = $state<AboutResponse | null>(null);
	let providers = $state<EnrichmentProviderResponse[]>([]);
	let loaded = $state(false);

	const credits = $derived(creditsFor(providers));

	onMount(async () => {
		const [aboutResult, providersResult] = await Promise.all([
			getAbout(),
			listEnrichmentProviders()
		]);
		about = aboutResult.data ?? null;
		// Without the permission to list sources there is simply nothing to credit here.
		providers = providersResult.data ?? [];
		loaded = true;
	});
</script>

<svelte:head>
	<title>About - Menagerist</title>
</svelte:head>

<Page width="reading">
	<BackButton peer fallback={resolve('/settings')} />

	<div>
		<h1 class="font-heading text-3xl font-semibold tracking-tight">About</h1>
		<p class="mt-1 text-muted-foreground">
			Which version this is, where it comes from and who to credit.
		</p>
	</div>

	{#if loaded && about === null}
		<p class="text-sm text-destructive">Couldn't load this just now. Try again later.</p>
	{:else if about}
		<section aria-labelledby="about-app" class="space-y-2" data-testid="about-app">
			<h2 id="about-app" class="font-heading text-lg font-semibold">This install</h2>
			<p class="text-sm">{productName(about.name)} v{about.current_version}</p>
			{#if about.repository_url}
				<!-- eslint-disable svelte/no-navigation-without-resolve -- external link, not an app route -->
				<a
					href={about.repository_url}
					target="_blank"
					rel="noopener noreferrer"
					class="inline-flex items-center gap-1.5 text-sm underline underline-offset-4 pointer-coarse:min-h-11 pointer-coarse:items-center"
				>
					Source code
					<ExternalLink class="size-3.5" aria-hidden="true" />
					<span class="sr-only">(opens in a new tab)</span>
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{/if}
		</section>
	{/if}

	{#if credits.length > 0}
		<section aria-labelledby="about-credits" class="space-y-3" data-testid="about-credits">
			<h2 id="about-credits" class="font-heading text-lg font-semibold">Credits</h2>
			<ul class="divide-y rounded-xl border">
				{#each credits as credit (credit.key)}
					<li class="flex items-center gap-3 px-3 py-2">
						<!-- A fixed column, so names and notices line up whether or not a source has a logo. -->
						<span
							class="flex w-24 shrink-0 items-center justify-center rounded-md px-1.5 py-1 dark:bg-white"
						>
							{#if credit.logo}
								<img src={credit.logo} alt="{credit.label} logo" class="h-6 w-auto max-w-full" />
							{/if}
						</span>
						<div class="min-w-0 space-y-0.5">
							<p class="text-sm font-medium">
								{#if credit.website}
									<!-- eslint-disable svelte/no-navigation-without-resolve -- external link, not an app route -->
									<a
										href={credit.website}
										target="_blank"
										rel="noopener noreferrer"
										class="underline underline-offset-4"
									>
										{credit.label}<span class="sr-only"> (opens in a new tab)</span>
									</a>
									<!-- eslint-enable svelte/no-navigation-without-resolve -->
								{:else}
									{credit.label}
								{/if}
							</p>
							<p class="text-sm text-muted-foreground">{credit.notice}</p>
						</div>
					</li>
				{/each}
			</ul>
		</section>
	{/if}
</Page>

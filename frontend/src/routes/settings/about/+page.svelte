<script lang="ts">
	import { onMount } from 'svelte';
	import { ExternalLink } from '@lucide/svelte';
	import {
		getAbout,
		getVersionDetail,
		listSourceCredits,
		type AboutResponse,
		type SourceCreditResponse,
		type VersionDetailResponse
	} from '$lib/api/client';
	import { auth } from '$lib/auth.svelte.js';
	import BackButton from '$lib/components/back-button.svelte';
	import Page from '$lib/components/page.svelte';
	import { resolve } from '$app/paths';
	import { buildRows, creditsFromList, productName } from '$lib/about';

	// What this install is and where its source lives, and the credit each outside source asks
	// for while it is used: those that are on, and those turned off while a picture kept from
	// them still exists, since the credit goes with what the source supplied.
	let about = $state<AboutResponse | null>(null);
	let owed = $state<SourceCreditResponse[]>([]);
	let build = $state<VersionDetailResponse | null>(null);
	let loaded = $state(false);

	const credits = $derived(creditsFromList(owed));
	const rows = $derived(build ? buildRows(build) : []);

	onMount(async () => {
		// The build is for people who may read diagnostics; asking anyone else would only be refused.
		const [aboutResult, creditsResult, buildResult] = await Promise.all([
			getAbout(),
			listSourceCredits(),
			auth.can('system:diagnostics:read') ? getVersionDetail() : undefined
		]);
		build = buildResult?.data ?? null;
		about = aboutResult.data ?? null;
		// Without the permission to list sources there is simply nothing to credit here.
		owed = creditsResult.data ?? [];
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

	{#if rows.length > 0}
		<section aria-labelledby="about-build" class="space-y-3" data-testid="about-build">
			<h2 id="about-build" class="font-heading text-lg font-semibold">Build</h2>
			<dl class="divide-y rounded-xl border">
				{#each rows as row (row.label)}
					<div class="flex items-start justify-between gap-4 px-3 py-2">
						<dt class="text-sm text-muted-foreground">{row.label}</dt>
						<dd class="max-w-[60%] text-right font-mono text-sm break-all">{row.value}</dd>
					</div>
				{/each}
			</dl>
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
							{#if credit.turnedOff}
								<p class="text-xs text-muted-foreground" data-testid="credit-turned-off">
									Turned off, and credited because pictures kept from it are still here.
								</p>
							{/if}
						</div>
					</li>
				{/each}
			</ul>
		</section>
	{/if}
</Page>

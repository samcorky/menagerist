/** Stands in for SvelteKit's `$app/paths`: a route's path with its `[param]`s filled in, no base. */
export function resolve(route: string, params: Record<string, string> = {}): string {
	return route.replace(/\[(\w+)\]/g, (_, name: string) => params[name] ?? '');
}

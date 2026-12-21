import {
	changePassword as apiChangePassword,
	getAuthStatus,
	getCurrentUser,
	getMyPermissions,
	setupFirstAdmin,
	signIn as apiSignIn,
	signOut as apiSignOut,
	updateCurrentUser,
	type UserResponse
} from '$lib/api/client';
import { registerAuthHandlers, resetAuthEvents } from '$lib/api/auth-events';
import { clearAllEtags } from '$lib/api/etagStore';
import { clearDrafts, saveDrafts } from '$lib/drafts';
import { OFFLINE_MESSAGE } from '$lib/offline';
import { memory } from '$lib/memory.svelte';
import { sinceSummary } from '$lib/since.svelte';
import { preferences } from '$lib/preferences.svelte';
import { savedAreas } from '$lib/saved-areas.svelte';
import {
	authErrorMessage,
	DISPLAY_NAME_MESSAGE,
	isPasswordUnchanged,
	type Permission
} from '$lib/auth';

export type AuthResult = { ok: true } | { ok: false; message: string };
/** A password change refused for a reason that belongs next to the new-password field. */
export type ChangePasswordResult = AuthResult | { ok: false; message: string; field: 'new' };
export type SetupResult = { ok: true; claimed: Record<string, number> } | AuthResult;

type SessionOutcome = 'signed-in' | 'signed-out' | 'failed';

/**
 * The signed-in account and what it may do. No password is ever kept here;
 * the session itself lives in an HttpOnly cookie the page cannot read.
 */
class AuthController {
	user = $state.raw<UserResponse | null>(null);
	permissions = $state.raw<ReadonlySet<Permission>>(new Set());
	setupRequired = $state(false);
	/** True once the first status check has finished. */
	ready = $state(false);
	/** True when the status check could not reach the server. */
	loadFailed = $state(false);
	/** Set by an interactive sign-in so the device-name dialog can ask once, then cleared. */
	deviceNamePromptDue = $state(false);
	/** Set by an explicit sign-out so the sign-in page does not ask to return here. */
	leftOnPurpose = $state(false);
	/** True when the server ended a live session (it timed out or was revoked), not the person. */
	sessionExpired = $state(false);

	signedIn = $derived(this.user !== null);
	passwordExpired = $derived(this.user?.password_expired ?? false);
	isAdmin = $derived(this.user?.role === 'admin');

	constructor() {
		registerAuthHandlers({
			onUnauthenticated: () => {
				this.sessionExpired = this.user !== null && !this.leftOnPurpose;
				// Before clearing, while the forms are still on screen to ask.
				if (this.sessionExpired && this.user) saveDrafts(this.user.id);
				this.clearSession();
			},
			onSetupRequired: () => {
				this.clearSession();
				this.setupRequired = true;
			},
			onPasswordExpired: () => {
				if (this.user && !this.user.password_expired) {
					this.user = { ...this.user, password_expired: true };
					this.permissions = new Set();
				}
			}
		});
	}

	/** Whether the signed-in account holds `permission`. */
	can(permission: Permission): boolean {
		return this.permissions.has(permission);
	}

	/** Check setup status and the current session; safe to call again to retry. */
	async init(): Promise<void> {
		this.loadFailed = false;
		try {
			const status = await getAuthStatus();
			if (status.error || !status.data) {
				this.loadFailed = true;
				return;
			}
			this.setupRequired = status.data.setup_required;
			if (!this.setupRequired && (await this.loadSession()) === 'failed') {
				this.loadFailed = true;
				return;
			}
			this.ready = true;
		} catch {
			this.loadFailed = true;
		}
	}

	/** Reload the account and permissions, e.g. after the account was edited. */
	async refresh(): Promise<void> {
		await this.loadSession();
	}

	async signIn(username: string, password: string): Promise<AuthResult> {
		try {
			const result = await apiSignIn({ body: { username, password } });
			if (result.error || !result.data) return { ok: false, message: authErrorMessage(result) };
			this.beginSession();
			if ((await this.loadSession()) !== 'signed-in') {
				return {
					ok: false,
					message: 'Signed in, but your account could not be loaded. Try again.'
				};
			}
			// Keep only this account's drafts: another person's never show here.
			if (this.user) clearDrafts(this.user.id);
			this.deviceNamePromptDue = true;
			return { ok: true };
		} catch {
			return { ok: false, message: OFFLINE_MESSAGE };
		}
	}

	/**
	 * Create the first administrator. The session cookie is set at once, but the
	 * account is not treated as signed in until `finishSetup`, so the page can
	 * show what happened to existing data first.
	 */
	async setup(username: string, displayName: string, password: string): Promise<SetupResult> {
		try {
			const result = await setupFirstAdmin({
				body: { username, display_name: displayName, password }
			});
			if (result.error || !result.data) return { ok: false, message: authErrorMessage(result) };
			this.beginSession();
			return { ok: true, claimed: result.data.claimed };
		} catch {
			return { ok: false, message: OFFLINE_MESSAGE };
		}
	}

	async finishSetup(): Promise<void> {
		// Load first, so the guard never sees "set up, signed out" and bounces to sign-in.
		await this.loadSession();
		this.setupRequired = false;
	}

	/**
	 * Sign out. Local state is cleared first, so the route guard shows the sign-in page at once;
	 * the returned promise settles when the server has answered. If it did not end the session,
	 * the true state is reloaded so the page never claims a live session is over.
	 */
	async signOut(): Promise<AuthResult> {
		this.leftOnPurpose = true;
		clearDrafts();
		this.clearSession();
		let failure: string | null = null;
		try {
			// keepalive lets the request finish even if the page navigates away meanwhile.
			const result = await apiSignOut({ keepalive: true });
			if (!result.response) failure = OFFLINE_MESSAGE;
			// 401 means the session had already ended.
			else if (!result.response.ok && result.response.status !== 401) {
				failure = authErrorMessage(result);
			}
		} catch {
			failure = OFFLINE_MESSAGE;
		}
		if (failure === null) return { ok: true };
		this.leftOnPurpose = false;
		await this.loadSession();
		return { ok: false, message: failure };
	}

	async changePassword(
		currentPassword: string,
		newPassword: string
	): Promise<ChangePasswordResult> {
		try {
			const result = await apiChangePassword({
				body: { current_password: currentPassword, new_password: newPassword }
			});
			if (result.error || !result.data) {
				const message = authErrorMessage(result);
				return isPasswordUnchanged(result.error)
					? { ok: false, message, field: 'new' }
					: { ok: false, message };
			}
			clearAllEtags();
			resetAuthEvents();
			await this.loadSession();
			return { ok: true };
		} catch {
			return { ok: false, message: OFFLINE_MESSAGE };
		}
	}

	/** Rename the signed-in account; the menu picks the new name up at once. */
	async updateDisplayName(displayName: string): Promise<AuthResult> {
		try {
			const result = await updateCurrentUser({ body: { display_name: displayName.trim() } });
			if (result.response?.status === 422) return { ok: false, message: DISPLAY_NAME_MESSAGE };
			if (result.error || !result.data) return { ok: false, message: authErrorMessage(result) };
			this.user = result.data;
			return { ok: true };
		} catch {
			return { ok: false, message: OFFLINE_MESSAGE };
		}
	}

	/** Show the account a write returned, such as a new picture, without a refetch. */
	adoptUser(user: UserResponse): void {
		if (this.user?.id === user.id) this.user = user;
	}

	/** Start fresh: nothing cached for the previous person may show for the next. */
	private beginSession(): void {
		clearAllEtags();
		resetAuthEvents();
		this.leftOnPurpose = false;
		this.sessionExpired = false;
	}

	private clearSession(): void {
		this.user = null;
		this.permissions = new Set();
		preferences.clear();
		memory.clear();
		sinceSummary.reset();
		savedAreas.reset();
		clearAllEtags();
	}

	private async loadSession(): Promise<SessionOutcome> {
		try {
			const me = await getCurrentUser();
			if (me.response?.status === 401) {
				this.clearSession();
				return 'signed-out';
			}
			if (me.error || !me.data) return 'failed';
			// An expired password makes content routes answer 403, so skip the call.
			const permissions = me.data.password_expired ? null : await getMyPermissions();
			this.user = me.data;
			// Not awaited: the kept copy applies at once and the app needn't wait for the rest.
			if (!me.data.password_expired) {
				const loading = [preferences.load(me.data.id), memory.load(me.data.id)];
				// A summary that cannot be worked out is skipped; it must never get in the way.
				sinceSummary.begin(Promise.all(loading)).catch(() => {});
			}
			this.permissions =
				!permissions || permissions.error || !permissions.data
					? new Set()
					: new Set(permissions.data.permissions);
			return 'signed-in';
		} catch {
			return 'failed';
		}
	}
}

export const auth = new AuthController();

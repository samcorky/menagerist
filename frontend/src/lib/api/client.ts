import { client } from './generated/client.gen';
import type { LookupRecordResponse } from './generated';
import { proxyAwareFetch } from '$lib/proxy-answer';

// Register the ETag interceptor.
import './etag-interceptor';
// 401 / password-expired handling.
import './auth-interceptor';
// Tracks whether the server can be reached.
import './offline-interceptor';
// Says whether the app runs installed or in a browser tab.
import './display-mode-interceptor';
// Names the time zone "today" is read in.
import './time-zone-interceptor';

// Use relative URL in browser, fallback to localhost for Node tests.
const defaultBase = typeof window !== 'undefined' ? '' : 'http://localhost';
// A proxy answering for a server that is not there (mid-deployment) counts as unreachable.
client.setConfig({ baseUrl: defaultBase, fetch: proxyAwareFetch });

export * from './generated';
export { client };

/**
 * A record a source offers, in the fields every answer about one shares. The API sends it only
 * as part of a larger record (`LookupRecordResponse`), so its schema is not generated alone.
 */
export type CandidateResponse = Pick<
	LookupRecordResponse,
	'external_id' | 'title' | 'details' | 'image_url' | 'url' | 'link_detail'
>;

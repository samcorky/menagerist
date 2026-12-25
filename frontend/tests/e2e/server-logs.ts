import { tmpdir } from 'node:os';
import { join } from 'node:path';

/** The directory the e2e backends and workers write their logs to, one file each. */
export const SERVER_LOG_DIR = join(tmpdir(), 'menagerist-e2e-logs');

/** The log file of the backend or worker of the instance `name` (`w0`, `w1`, ... `auth`). */
export function serverLogPath(name: string, role: 'backend' | 'worker'): string {
	return join(SERVER_LOG_DIR, `${name}-${role}.log`);
}

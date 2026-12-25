// Runs a server command and copies its output to a log file as well as passing it on (no dependencies).
//
//   node tee-log.mjs <log-file> <command...>
//
// Playwright starts each backend and worker, so a test cannot read what they print. The file lets
// a failed test attach what its backend logged while it ran (see fixtures.ts), which is the
// traceback behind a 500. Stdout and stderr stay as they were, so Playwright still sees the
// worker's "worker started" line.
import { spawn } from 'node:child_process';
import { createWriteStream, mkdirSync } from 'node:fs';
import { dirname } from 'node:path';

const [file, ...command] = process.argv.slice(2);
if (!file || command.length === 0) {
	console.error('usage: node tee-log.mjs <log-file> <command...>');
	process.exit(2);
}

mkdirSync(dirname(file), { recursive: true });
const log = createWriteStream(file, { flags: 'w' });
const child = spawn(command.join(' '), { shell: true, stdio: ['ignore', 'pipe', 'pipe'] });

child.stdout.on('data', (chunk) => {
	log.write(chunk);
	process.stdout.write(chunk);
});
child.stderr.on('data', (chunk) => {
	log.write(chunk);
	process.stderr.write(chunk);
});
child.on('exit', (code) => process.exit(code ?? 1));
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));

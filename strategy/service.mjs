import { createInterface } from 'node:readline';
import { readFileSync } from 'node:fs';

const catalog = JSON.parse(readFileSync(new URL('./routes.json', import.meta.url), 'utf8'));
const route = catalog.routes[process.argv[2] ?? catalog.default];
if (!route) throw new Error('Unknown strategy');
const Strategy = (await import(route.module))[route.entry];
const strategy = new Strategy({ actionTimeoutMs: 60000 });
for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    if (!line.trim()) continue;
    try {
        const request = JSON.parse(line);
        const decision = request.command === 'fail' ? strategy.fail(request.reason) : strategy.next(request.state, { prepareOnly: request.command === 'prepare' });
        process.stdout.write(`${JSON.stringify({ decision, step: strategy.step, bindings: strategy.bindings })}\n`);
    } catch (error) {
        strategy.fail(error.message);
        process.stdout.write(`${JSON.stringify({ error: error.message })}\n`);
    }
}

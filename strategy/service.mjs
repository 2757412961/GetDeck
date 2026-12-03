import { createInterface } from 'node:readline';
import { UtopiaFtkStrategy } from './utopia-ftk.mjs';

const strategy = new UtopiaFtkStrategy({ actionTimeoutMs: 60000 });
for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    if (!line.trim()) continue;
    try {
        const request = JSON.parse(line);
        const decision = request.command === 'fail' ? strategy.fail(request.reason) : strategy.next(request.state);
        process.stdout.write(`${JSON.stringify({ decision, step: strategy.step, bindings: strategy.bindings })}\n`);
    } catch (error) {
        strategy.fail(error.message);
        process.stdout.write(`${JSON.stringify({ error: error.message })}\n`);
    }
}

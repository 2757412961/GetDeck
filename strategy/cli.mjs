import { createInterface } from 'node:readline';
import { readFile } from 'node:fs/promises';
import { UtopiaFtkStrategy } from './utopia-ftk.mjs';
import { demoObservations } from './examples/utopia-demo.mjs';

const strategy = new UtopiaFtkStrategy();
function consume(state) {
    const result = strategy.next(state);
    process.stdout.write(`${JSON.stringify({ revision: state?.revision, ...result })}\n`);
    return result;
}
try {
    const args = process.argv.slice(2);
    if (args.length === 1 && args[0] === '--demo') {
        for (const state of demoObservations()) {
            const result = consume(state);
            if (['paused', 'unsupported'].includes(result.status)) throw new Error(result.reason);
        }
    } else if (args.length === 2 && args[0] === '--replay') {
        const frames = JSON.parse(await readFile(args[1], 'utf8'));
        if (!Array.isArray(frames)) throw new Error('回放文件必须是完整观察对象的 JSON 数组');
        for (const frame of frames) consume(frame);
    } else if (args.length === 0) {
        // One complete observation per line; output is one decision per line.
        const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
        for await (const line of lines) {
            if (line.trim()) consume(JSON.parse(line));
        }
    } else throw new Error('用法: node strategy/cli.mjs [--demo | --replay observations.json]');
} catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 1;
}

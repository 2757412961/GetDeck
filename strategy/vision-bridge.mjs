// Reuse exactly the browser's Rust image hash implementation, not a Python approximation.
import { readFile } from 'node:fs/promises';
import { createInterface } from 'node:readline';
import { initSync, Database, get_phash_raw } from '../core-wasm/pkg/core_wasm.js';

initSync({ module: await readFile(new URL('../core-wasm/pkg/core_wasm_bg.wasm', import.meta.url)) });
const database = new Database();
database.load_database(await readFile(new URL('../public/card_data.json', import.meta.url), 'utf8'));
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of lines) {
    if (!line.trim()) continue;
    try {
        const { crops } = JSON.parse(line);
        const matches = crops.map(crop => {
            const rgba = Buffer.from(crop.rgba, 'base64');
            if (rgba.length !== 128 * 128 * 4) throw Error('Expected 128x128 RGBA crop');
            const hash = get_phash_raw(rgba, 128, 128);
            return { hash, matches: Array.from(database.find_best_match(hash, crop.type ?? 'standard')) };
        });
        process.stdout.write(`${JSON.stringify({ matches })}\n`);
    } catch (error) {
        process.stdout.write(`${JSON.stringify({ error: error.message })}\n`);
    }
}

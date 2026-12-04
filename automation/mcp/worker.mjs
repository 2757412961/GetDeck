// Python IPC -> MCP client -> pinned local ygocdb MCP server.
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const client = new Client({ name: 'getdeck-pilot', version: '1.0.0' });
const transport = new StdioClientTransport({
    command: process.execPath,
    args: [fileURLToPath(new URL('./node_modules/ygocdb-mcp-server/dist/index.js', import.meta.url))],
    env: { TRANSPORT: 'stdio', ...(process.env.YGOCDB_API_URL ? { YGOCDB_API_URL: process.env.YGOCDB_API_URL } : {}) },
    stderr: 'pipe',
});
// Drain diagnostics without requiring stderr to exist in the windowed EXE.
transport.stderr.on('data', () => {});
const abort = new AbortController();
let connected = false;
let closing = false;
async function close() {
    if (closing) return;
    closing = true;
    abort.abort();
    await client.close();
}
// This callback also runs while the for-await body is waiting for a slow call.
process.stdin.on('end', () => { void close().finally(() => process.exit(0)); });
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
try {
    for await (const line of lines) {
        if (!line.trim()) continue;
        try {
            const { query, command } = JSON.parse(line);
            if (command !== 'status' && (typeof query !== 'string' || !query.trim() || query.length > 200)) {
                throw new Error('Expected a card search query of 1-200 characters');
            }
            const options = { timeout: 8000, maxTotalTimeout: 8000, signal: abort.signal };
            if (!connected) {
                await client.connect(transport, options);
                connected = true;
            }
            if (command === 'status') {
                const result = await client.listTools({}, options);
                process.stdout.write(`${JSON.stringify({ tools: result.tools.map(tool => tool.name) })}\n`);
                continue;
            }
            const result = await client.callTool({ name: 'search_cards', arguments: { query } }, undefined, options);
            const text = result.content?.filter(item => item.type === 'text').map(item => item.text).join('\n');
            if (result.isError) throw new Error(text || 'YGOCDB MCP lookup failed');
            const data = JSON.parse(text);
            if (!Array.isArray(data.result)) throw new Error('Malformed ygocdb search result');
            process.stdout.write(`${JSON.stringify({ result: data.result })}\n`);
        } catch (error) {
            if (!closing) process.stdout.write(`${JSON.stringify({ error: error.message })}\n`);
        }
    }
} finally {
    await close();
}

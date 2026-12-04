import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { createInterface } from 'node:readline';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

test('real MCP server returns API data and EOF stops a pending request and its child', { timeout: 15000 }, async t => {
    const queries = [];
    let pending;
    let connectionClosed;
    const closed = new Promise(resolve => { connectionClosed = resolve; });
    const waiting = new Promise(resolve => { pending = resolve; });
    const server = createServer((req, res) => {
        const query = new URL(req.url, 'http://localhost').searchParams.get('search');
        queries.push(query);
        if (query === 'slow') { req.socket.on('close', connectionClosed); pending(); return; }
        if (query === 'error') { res.writeHead(503); res.end('unavailable'); return; }
        res.setHeader('content-type', 'application/json');
        res.end(JSON.stringify({ result: [{ cid: 4007, id: 89631139, cn_name: '青眼白龙' }] }));
    });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    t.after(() => { server.closeAllConnections(); server.close(); });
    const child = spawn(process.execPath, [fileURLToPath(new URL('./worker.mjs', import.meta.url))], {
        env: { ...process.env, YGOCDB_API_URL: `http://127.0.0.1:${server.address().port}` },
        windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
    });
    let diagnostics = '';
    child.stderr.on('data', data => { diagnostics += data; });
    t.after(() => { if (child.exitCode === null) child.kill(); });
    const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
    const send = query => child.stdin.write(`${JSON.stringify({ query })}\n`);
    child.stdin.write(`${JSON.stringify({ command: 'status' })}\n`);
    assert.deepEqual(JSON.parse((await lines.next()).value).tools, ['search_cards', 'get_card_by_id', 'get_card_image']);
    send('青眼白龙');
    const first = await lines.next();
    assert.equal(first.done, false, diagnostics);
    assert.equal(JSON.parse(first.value).result[0].id, 89631139);
    send('error');
    assert.match(JSON.parse((await lines.next()).value).error, /503/);
    send('');
    assert.match(JSON.parse((await lines.next()).value).error, /Expected/);
    send('slow');
    await waiting;
    const exited = once(child, 'exit');
    child.stdin.end();
    const [code] = await exited;
    assert.equal(code, 0, diagnostics);
    await closed;
    assert.deepEqual(queries, ['青眼白龙', 'error', 'slow']);
});

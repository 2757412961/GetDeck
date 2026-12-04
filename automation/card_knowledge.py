"""Optional reference data from MCP; never evidence of the current game state."""
import copy
import json
import os
import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from .bridge import NodeBridge
from .config import DATA_DIR, ROOT


class McpBridge(NodeBridge):
    def __init__(self):
        self._close_lock = threading.Lock()
        self._closed = False
        super().__init__("automation/mcp/worker.mjs", timeout=12)

    def close(self):
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            self._close()

    def _close(self):
        # EOF lets the client close its own MCP child, even during a network call.
        if not self.process.stdin.closed:
            self.process.stdin.close()
        if self.process.poll() is None:
            try:
                self.process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                                   creationflags=subprocess.CREATE_NO_WINDOW,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        super().close()


class CardKnowledge:
    TTL = 7 * 24 * 60 * 60
    RETRY_SECONDS = 60
    MAX_ENTRIES = 512

    def __init__(self, enabled=True, cache_path=None, bridge_factory=McpBridge):
        self.enabled = enabled
        self.cache_path = Path(cache_path) if cache_path is not None else DATA_DIR / "ygocdb-cache.json"
        self.bridge_factory = bridge_factory
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.jobs = queue.Queue(maxsize=128)
        self.events = deque(maxlen=128)
        self.entries = {}
        self.requested, self.pending = set(), set()
        self.retry_at = {}
        self.bridge, self.thread = None, None
        if enabled:
            try:
                stored = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    self.entries = {key: value for key, value in stored.items()
                                    if self._valid_record(key, value)}
                    self._trim()
            except (OSError, ValueError, TypeError):
                pass

    def _valid_record(self, key, value):
        return (isinstance(value, dict) and value.get("source") == "ygocdb-mcp"
                and type(value.get("cid")) is int and str(value["cid"]) == key
                and type(value.get("password")) is int and 0 < value["password"] < 100000000
                and isinstance(value.get("name"), dict) and isinstance(value.get("text"), dict)
                and isinstance(value.get("data"), dict)
                and type(value.get("fetchedAt")) in (int, float)
                and 0 <= time.time() - value["fetchedAt"] < self.TTL)

    def _trim(self):
        if len(self.entries) > self.MAX_ENTRIES:
            keys = sorted(self.entries, key=lambda key: self.entries[key]["fetchedAt"], reverse=True)
            self.entries = {key: self.entries[key] for key in keys[:self.MAX_ENTRIES]}

    def update(self, result):
        if not self.enabled or self.closed.is_set():
            return
        with self.lock:
            for card in (*result.get("cards", ()), *result.get("promptCards", ())):
                cid = card.get("cardId")
                if type(cid) is not int or cid <= 0 or card.get("faceUp") is False:
                    continue
                key = str(cid)
                self.requested.add(key)
                if (key in self.pending or self._valid_record(key, self.entries.get(key))
                        or self.retry_at.get(key, 0) > time.monotonic()):
                    continue
                try:
                    self.jobs.put_nowait(cid)
                except queue.Full:
                    continue
                self.pending.add(key)
            if self.pending and self.thread is None:
                self.thread = threading.Thread(target=self._work, name="ygocdb-knowledge", daemon=True)
                self.thread.start()

    def snapshot(self):
        with self.lock:
            return copy.deepcopy({key: value for key, value in self.entries.items()
                                  if key in self.requested and self._valid_record(key, value)})

    def drain_events(self):
        with self.lock:
            events = list(self.events)
            self.events.clear()
            return events

    def _work(self):
        catalog = None
        while not self.closed.is_set():
            try:
                cid = self.jobs.get(timeout=0.1)
            except queue.Empty:
                continue
            key = str(cid)
            try:
                if catalog is None:
                    cards = json.loads((ROOT / "public/card_data.json").read_text(encoding="utf-8"))
                    catalog = {card["id"]: card["name"] for card in cards}
                name = catalog.get(cid)
                if not name:
                    raise ValueError("Card CID missing from the local catalog")
                with self.lock:
                    if self.closed.is_set():
                        break
                    if self.bridge is None:
                        self.bridge = self.bridge_factory()
                    bridge = self.bridge
                response = bridge.request({"query": name})
                record = self._record(cid, response)
                with self.lock:
                    if self.closed.is_set():
                        break
                    self.entries[key] = record
                    self._trim()
                    self.events.append({"event": "card-knowledge", "status": "ready", "cid": cid, "card": record})
                self._save()
            except Exception as error:
                with self.lock:
                    if not self.closed.is_set():
                        self.retry_at[key] = time.monotonic() + self.RETRY_SECONDS
                        self.events.append({"event": "card-knowledge", "status": "error", "cid": cid,
                                            "reason": str(error)})
                # A timed-out or broken IPC stream cannot be reused for another card.
                if isinstance(error, (TimeoutError, BrokenPipeError, RuntimeError)):
                    with self.lock:
                        bridge, self.bridge = self.bridge, None
                    if bridge:
                        bridge.close()
            finally:
                with self.lock:
                    self.pending.discard(key)

    def _record(self, cid, response):
        results = response.get("result") if isinstance(response, dict) else None
        if not isinstance(results, list):
            raise ValueError("Malformed ygocdb search result")
        matches = [card for card in results if isinstance(card, dict) and type(card.get("cid")) is int
                   and card["cid"] == cid]
        if len(matches) != 1:
            raise ValueError("YGOCDB result did not uniquely match the recognized CID")
        card = matches[0]
        record = {"source": "ygocdb-mcp", "cid": cid, "password": card.get("id"), "fetchedAt": time.time(),
                  "name": {"zh": card.get("cn_name") or card.get("sc_name"),
                           "ja": card.get("jp_name"), "en": card.get("en_name"), "md": card.get("md_name")},
                  "text": card.get("text"), "data": card.get("data")}
        if not self._valid_record(str(cid), record):
            raise ValueError("YGOCDB card lacks a valid password, text or base data")
        return record

    def _save(self):
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.cache_path.with_suffix(".tmp")
            with self.lock:
                data = json.dumps(self.entries, ensure_ascii=False)
            temporary.write_text(data, encoding="utf-8")
            temporary.replace(self.cache_path)
        except OSError as error:
            with self.lock:
                self.events.append({"event": "card-knowledge", "status": "cache-error", "reason": str(error)})

    def close(self):
        self.closed.set()
        with self.lock:
            bridge, self.bridge = self.bridge, None
        if bridge:
            bridge.close()
        if self.thread:
            self.thread.join(timeout=1)

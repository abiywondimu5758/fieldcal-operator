"""A small MCP client over streamable HTTP, and the relay loop that connects us to Sim Hours without a public URL."""
import json, threading, time
from concurrent.futures import ThreadPoolExecutor
import httpx


class ToolError(RuntimeError):
    """The other side answered, and the answer was a refusal or an error."""


class McpClient:
    def __init__(self, url, token, timeout=30, transport=None):
        self.url, self.http = url, httpx.Client(timeout=timeout, transport=transport, headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})
        self.session, self.n, self.lock = None, 0, threading.Lock()

    def _rpc(self, method, params=None, notify=False):
        with self.lock:
            self.n += 1
            n = self.n
        body = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({} if notify else {"id": n})}
        head = {"Mcp-Session-Id": self.session} if self.session else {}
        try:
            r = self.http.post(self.url, json=body, headers=head)
        except httpx.TransportError as e:
            raise ConnectionError(f"{method}: {type(e).__name__}") from e
        if r.status_code == 404 and self.session:
            self.session = None
            raise ConnectionError("the MCP session ended")
        if r.status_code >= 500 or r.status_code in (408, 429):
            raise ConnectionError(f"{method} answered {r.status_code}")
        if r.status_code >= 400:
            raise ToolError(f"{method} answered {r.status_code}: {r.text[:200]}")
        if method == "initialize":
            self.session = r.headers.get("mcp-session-id")
        if notify:
            return None
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            docs = [json.loads(l[5:]) for l in r.text.splitlines() if l.startswith("data:") and l[5:].strip()]
            doc = next((d for d in docs if d.get("id") == n), None)
            if doc is None:
                raise ConnectionError(f"{method}: the stream ended without an answer")
        else:
            doc = r.json()
        if doc.get("error"):
            raise ToolError(json.dumps(doc["error"])[:400])
        return doc.get("result") or {}

    def connect(self):
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "fieldcal-operator", "version": "1.0.0"}})
        self._rpc("notifications/initialized", notify=True)

    def tools(self):
        out, cursor = [], None
        while True:
            r = self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            out += r.get("tools", [])
            cursor = r.get("nextCursor")
            if not cursor:
                return out

    def call(self, name, args, tries=3):
        """Retries only when no answer came back. Every write carries an idempotency key, so a retry is safe."""
        for i in range(tries):
            try:
                if self.session is None and self.n == 0:
                    self.connect()
                r = self._rpc("tools/call", {"name": name, "arguments": args})
                break
            except ConnectionError:
                if i == tries - 1:
                    raise
                time.sleep(0.5 * 2 ** i)
                if self.session is None:
                    self.connect()
        out = r.get("structuredContent")
        if out is None:
            text = "\n".join(c.get("text", "") for c in r.get("content", []) if c.get("type") == "text")
            try:
                out = json.loads(text)
            except ValueError:
                out = {"text": text}
        if r.get("isError"):
            raise ToolError(json.dumps(out, ensure_ascii=False)[:600])
        return out


class Relay:
    """endpoint_inbox_next → endpoint_inbox_ack → handle → endpoint_reply. The relay protocol is the one from Week 2."""

    def __init__(self, client, handle, log=lambda **k: None, workers=6):
        self.c, self.handle, self.log = client, handle, log
        self.pool, self.stop = ThreadPoolExecutor(workers), threading.Event()

    def run(self):
        wait = 1
        while not self.stop.is_set():
            try:
                item = self.c.call("endpoint_inbox_next", {"wait_s": 20}, tries=1).get("item")
                wait = 1
            except (ConnectionError, ToolError) as e:
                self.log(relay="poll failed", why=str(e)[:200])
                self.stop.wait(wait)
                wait = min(wait * 2, 20)
                self.c.session, self.c.n = None, 0
                continue
            if item:
                self.pool.submit(self._one, item)
        self.pool.shutdown(wait=True)

    def _one(self, item):
        mid = item["message_id"]
        try:
            if not self.c.call("endpoint_inbox_ack", {"message_id": mid}).get("acked"):
                return              # someone else has it, or it is too old
            tool = item.get("tool") or ("describe" if item.get("kind") in ("health", "probe") else None)
            found = [item[k] for k in ("arguments", "args", "input", "payload") if isinstance(item.get(k), dict)]
            args = next((f for f in found if f), {})            # an empty object must not hide the real one
            self.log(relay="in", kind=item.get("kind"), tool=tool, args=args)
            try:
                reply = {"output": self.handle(tool, args)}
            except Exception as e:      # the caller gets a short code; the reason stays in our log
                self.log(relay="handler error", tool=tool, why=f"{type(e).__name__}: {e}", fields=sorted(args), item=sorted(item))
                reply = {"error": {"code": "tool_error"}}
            self.log(relay="out", tool=tool, **reply)
            self.c.call("endpoint_reply", {"message_id": mid, **reply})
        except Exception as e:
            self.log(relay="lost", message_id=mid, why=f"{type(e).__name__}: {e}")

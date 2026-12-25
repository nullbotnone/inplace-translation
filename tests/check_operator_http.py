"""Exercise the operator and Omni trust boundaries over HTTP without models or audio."""
import contextlib
import http.client
import json
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge


OMNI_PATH = "/omni/v1/chat/completions"


class StandInPipeline(bridge.Pipeline):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.restarted = threading.Event()

    def start(self):
        self.calls.append("start")
        self.state = "running"

    def stop(self):
        self.calls.append("stop")
        self.state = "stopped"

    def restart(self):
        self.calls.append("restart")
        self.restarted.set()

    def apply_instructions(self):
        self.calls.append("apply glossary")


class ModelServer(bridge.BaseHTTPRequestHandler):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers.get("Authorization") is not None, req))
        body = b'{"choices":[{"message":{"content":"Assistant: translated"}}]}'
        content_type = "application/json"
        if req.get("stream"):
            body = (b'data: {"choices":[{"delta":{"content":"Assistant: translated"}}]}\n\n'
                    b'data: [DONE]\n\n')
            content_type = "text/event-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class BridgeServer(bridge.ThreadingHTTPServer):
    use_lan_peer = False

    def get_request(self):
        sock, peer = super().get_request()
        # Exercise the production handler's peer check without opening a LAN socket.
        return (sock, ("192.0.2.20", peer[1])) if self.use_lan_peer else (sock, peer)


@contextlib.contextmanager
def serve(server, handler):
    with server(("127.0.0.1", 0), handler) as running:
        worker = threading.Thread(target=running.serve_forever, daemon=True)
        worker.start()
        try:
            yield running
        finally:
            running.shutdown()
            worker.join()


def request(port, method, path, headers=(), body=b"", *, status=200):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.putrequest(method, path, skip_host=True)
        for name, value in headers:
            connection.putheader(name, value)
        if method == "POST" and not any(name.lower() == "content-length" for name, _ in headers):
            connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body)
        response = connection.getresponse()
        assert response.status == status, f"{method} {path}: expected {status}, got {response.status}"
        return response.headers, response.read()
    finally:
        connection.close()


def check(console, captions, model, pipeline):
    port = console.server_port
    authority = f"localhost:{port}"
    host = [("Host", authority)]
    json_type = [("Content-Type", "application/json")]
    origin = [("Origin", f"http://{authority}")]
    browser = host + json_type + origin
    controls = ("/api/start", "/api/config", "/api/glossary", "/api/restart", "/api/stop")
    admin_reads = ("/admin", "/api/events", "/api/devices", "/api/glossary", "/api/glossary/example",
                   "/api/glossary/presets")
    model.calls = []

    headers, _ = request(port, "GET", "/admin", host)
    assert headers["Content-Security-Policy"] == "frame-ancestors 'none'"
    assert headers["Cache-Control"] == "no-store"
    _, glossary_data = request(port, "GET", "/api/glossary/presets", host)
    assert json.loads(glossary_data) == json.loads((bridge.HERE / "web/glossaries.json").read_text())
    headers, icon = request(port, "GET", "/app-icon.png", host)
    assert headers["Content-Type"] == "image/png"
    assert icon == (bridge.HERE / "macos/AppIcon.png").read_bytes()
    denied = {
        "missing Origin": host + json_type,
        "null Origin": host + json_type + [("Origin", "null")],
        "foreign Origin": host + json_type + [("Origin", "https://other.example")],
        "mismatched alias": host + json_type + [("Origin", f"http://127.0.0.1:{port}")],
        "mismatched scheme": host + json_type + [("Origin", f"https://{authority}")],
        "wrong port": host + json_type + [("Origin", "http://localhost:1")],
        "unapproved Host and Origin": json_type + [("Host", f"other.example:{port}"),
                                                    ("Origin", f"http://other.example:{port}")],
        "missing Host": json_type + origin,
        "duplicate Host": browser + host,
        "duplicate Origin": browser + origin,
        "forwarded headers alone": host + json_type + [("X-Forwarded-Host", authority),
                                                        ("X-Forwarded-Proto", "http")],
    }
    for path in controls:
        for headers in denied.values():
            request(port, "POST", path, headers, b'{"lead_ms":650,"text":"not saved"}', status=403)
        request(port, "POST", path, host + origin + [("Content-Type", "text/plain")],
                b'{}', status=415)
    assert pipeline.calls == [] and pipeline.state == "stopped"
    assert not bridge.CONFIG_PATH.exists() and not bridge.GLOSSARY_PATH.exists()
    print(f"Console writes: {len(denied)} unauthorized header combinations denied on each of "
          f"{len(controls)} routes (403); text/plain denied (415); no side effects.")

    for path in admin_reads:
        request(port, "GET", path, [("Host", f"other.example:{port}")], status=403)
        caption_port = captions.server_port
        request(caption_port, "GET", path, [("Host", f"localhost:{caption_port}")], status=403)
    other_authority = f"localhost:{captions.server_port}"
    request(captions.server_port, "POST", "/api/stop", json_type + [
        ("Host", other_authority), ("Origin", f"http://{other_authority}")], b"{}", status=403)

    console.use_lan_peer = True
    try:
        for path in admin_reads:
            request(port, "GET", path, host, status=403)
        for path in controls:
            request(port, "POST", path, browser + [("X-Forwarded-For", "127.0.0.1")],
                    b"{}", status=403)
        for path in ("/", "/captions", "/caption-style.js", "/caption-style.css", "/app-icon.png"):
            headers, body = request(port, "GET", path, [("Host", f"192.0.2.10:{port}")])
            assert body and headers.get("Content-Security-Policy") is None
    finally:
        console.use_lan_peer = False
    print(f"LAN peer: {len(admin_reads)} operator reads and 5 writes denied (403); listener and projector pages "
          "available (200). The separate caption listener denied operator requests (403).")

    _, body = request(port, "POST", "/api/start", browser, b"{}")
    assert json.loads(body)["state"] == "running"
    request(port, "POST", "/api/config", browser, b'{"lead_ms":650}')
    assert json.loads(bridge.CONFIG_PATH.read_text())["lead_ms"] == 650
    request(port, "POST", "/api/glossary", browser, b'{"text":"Grace Chapel"}')
    _, body = request(port, "GET", "/api/glossary", host)
    assert json.loads(body)["text"] == "Grace Chapel"
    request(port, "POST", "/api/restart", browser, b"{}")
    assert pipeline.restarted.wait(1)
    numeric = f"127.0.0.1:{port}"
    _, body = request(port, "POST", "/api/stop", json_type + [
        ("Host", numeric), ("Origin", f"http://{numeric}")], b"{}")
    assert json.loads(body)["state"] == "stopped"
    assert pipeline.calls == ["start", "apply glossary", "restart", "stop"]
    print("Same-origin JSON: Start, save 650 ms, save and read back the glossary, Restart and "
          "Stop all returned 200. The numeric loopback alias also worked.")

    with patch.object(bridge.subprocess, "Popen") as spawn:
        pipeline.cfg["engine"] = "omni"
        pipeline._launch_pipeline()
    (command,), kwargs = spawn.call_args
    base_url = urllib.parse.urlsplit(command[command.index("--responses_api_base_url") + 1])
    assert base_url.netloc == numeric and base_url.path == "/omni/v1"
    key = kwargs["env"]["OPENAI_API_KEY"]
    assert key and not any(key in arg for arg in command)
    assert "127.0.0.1" in kwargs["env"]["no_proxy"].split(",")
    internal = [("Host", base_url.netloc)] + json_type
    bearer = [("Authorization", f"Bearer {key}")]
    for headers in (internal, internal + [("Authorization", "Bearer invalid")],
                    internal + bearer + bearer, browser, browser + bearer,
                    internal + bearer + [("Sec-Fetch-Site", "same-origin")]):
        request(port, "POST", OMNI_PATH, headers, b"{}", status=403)
    console.use_lan_peer = True
    try:
        request(port, "POST", OMNI_PATH, internal + bearer, b"{}", status=403)
    finally:
        console.use_lan_peer = False
    request(port, "POST", "/api/start", internal + bearer, b"{}", status=403)
    assert not model.calls
    assert pipeline.calls == ["start", "apply glossary", "restart", "stop"]

    data = {"messages": [{"role": "system", "content": "Translate into Chinese."},
                         {"role": "user", "content": [{"type": "input_audio"}]}]}
    with patch.dict("os.environ", {"http_proxy": "http://127.0.0.1:1", "no_proxy": ""}):
        _, body = request(port, "POST", OMNI_PATH, internal + bearer, json.dumps(data).encode())
        assert json.loads(body)["choices"][0]["message"]["content"] == "translated"
        headers, body = request(port, "POST", OMNI_PATH, internal + bearer,
                                json.dumps(dict(data, stream=True)).encode())
    assert headers.get_content_type() == "text/event-stream"
    assert b"translated" in body and b"Assistant:" not in body and b"data: [DONE]" in body
    assert len(model.calls) == 2
    for path, had_auth, forwarded in model.calls:
        assert path == "/v1/chat/completions" and not had_auth
        assert forwarded["messages"] == [{"role": "user", "content": [
            {"type": "input_audio"}, {"type": "text", "text": "Translate into Chinese."}]}]
    with (patch.object(bridge, "OMNI_PYTHON", Path(sys.executable)),
          patch.object(bridge.subprocess, "Popen") as spawn):
        pipeline._launch_omni()
    (command,), _ = spawn.call_args
    assert command[command.index("--host") + 1] == "127.0.0.1"
    print("Omni: only the provisioned local client reached the model; JSON and SSE returned 200. "
          "The bearer did not reach the model or authorize operator writes. "
          "The bridge launches the model on loopback.")


def main():
    with tempfile.TemporaryDirectory() as folder:
        config, glossary = (Path(folder) / name for name in ("config.json", "glossary.txt"))
        with (patch.multiple(bridge, CONFIG_PATH=config, GLOSSARY_PATH=glossary,
                             lan_ip=lambda: "192.0.2.10"),
              serve(BridgeServer, bridge.Handler) as console,
              serve(BridgeServer, bridge.Handler) as captions,
              serve(bridge.ThreadingHTTPServer, ModelServer) as model):
            pipeline = StandInPipeline()
            with patch.multiple(bridge, pipeline=pipeline, HTTP_PORT=console.server_port,
                                OMNI_PORT=model.server_port):
                check(console, captions, model, pipeline)


if __name__ == "__main__":
    main()

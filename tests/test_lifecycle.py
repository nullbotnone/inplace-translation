"""Operator Start, Stop and Restart must leave only the current startup in charge (INT-14)."""
from contextlib import ExitStack
from http.client import HTTPConnection
import json
from pathlib import Path
from queue import Empty
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge


TIMEOUT = 5


def reached(event):
    if not event.wait(TIMEOUT):
        raise AssertionError("the lifecycle did not reach the expected barrier")


class Connection:
    def __init__(self, *, fail=False, ready=False):
        self.fail = fail
        self.connecting, self.release, self.closed = (threading.Event() for _ in range(3))
        self.messages = []
        if ready:
            self.release.set()

    def connect(self):
        self.connecting.set()
        reached(self.release)
        if self.fail:
            raise OSError("connection reset by peer")
        return self

    def send(self, data):
        self.messages.append(json.loads(data)["type"])

    def close(self):
        self.closed.set()

    def __iter__(self):
        self.closed.wait()
        return iter(())


class Console(ExitStack):
    def __init__(self, connections, *, port_open=None, engine="cascade"):
        super().__init__()
        with ExitStack() as setup:
            work = Path(setup.enter_context(TemporaryDirectory()))
            cfg = work / "config.json"
            cfg.write_text(json.dumps({"engine": engine}))
            for name, value in {"CONFIG_PATH": cfg, "GLOSSARY_PATH": work / "glossary.txt",
                                "OMNI_PYTHON": Path(sys.executable),
                                "lan_ip": lambda: "127.0.0.1"}.items():
                setup.enter_context(patch.object(bridge, name, value))
            if port_open is not None:
                setup.enter_context(patch.object(bridge, "port_open", side_effect=port_open))
            else:
                setup.enter_context(patch.object(bridge, "port_open", return_value=True))
            self.pipeline = bridge.Pipeline()
            setup.enter_context(patch.object(bridge, "pipeline", self.pipeline))
            setup.enter_context(patch.object(bridge.encoder, "ensure"))
            self.children, self.capture, self.workers = [], [], []
            self.connection_attempts = 0
            self.connections = connections
            popen, run = subprocess.Popen, self.pipeline._run

            def spawn(*args, **kwargs):
                child = popen(["sleep", "60"])
                self.children.append(child)
                return child

            def watch_start(*args):
                self.workers.append(threading.current_thread())
                run(*args)

            def connect(*args, **kwargs):
                i = self.connection_attempts
                self.connection_attempts += 1
                return self.connections[i].connect()

            console = self

            class Mic:
                def __init__(self, **kwargs):
                    console.capture.append(self)
                    self.closed = False

                def start(self):
                    self.active = True

                def close(self):
                    self.closed = True
                    self.active = False

            setup.enter_context(patch.object(subprocess, "Popen", side_effect=spawn))
            setup.enter_context(patch.object(self.pipeline, "_run", side_effect=watch_start))
            setup.enter_context(patch.dict(sys.modules, {
                "websockets.sync.client": SimpleNamespace(connect=connect),
                "sounddevice": SimpleNamespace(RawInputStream=Mic, query_devices=lambda: [],
                                               _terminate=lambda: None, _initialize=lambda: None),
            }))
            self.events = setup.enter_context(bridge.events.subscribe())
            self.server = bridge.ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
            setup.callback(self.server.server_close)
            setup.enter_context(patch.object(bridge, "HTTP_PORT", self.server.server_port))
            threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01},
                             daemon=True).start()
            setup.callback(self.server.shutdown)
            self.enter_context(setup.pop_all())
        self.callback(self.cleanup)

    def cleanup(self):
        for conn in self.connections:
            conn.release.set()
            conn.close()
        for worker in self.workers:
            worker.join(TIMEOUT)
        self.pipeline.stop()
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait(TIMEOUT)

    def post(self, action):
        port = self.server.server_port
        http = HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)
        try:
            http.request("POST", f"/api/{action}", "{}", {
                "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
            })
            reply = http.getresponse()
            if reply.status != 200:
                raise AssertionError(f"{action}: HTTP {reply.status}")
            payload = json.load(reply)
            print(f"POST /api/{action}: {reply.status} {payload['state']}, stoppable={payload['stoppable']}")
            return payload
        finally:
            http.close()

    def statuses(self):
        out = []
        while True:
            try:
                name, payload = self.events.get_nowait()
            except Empty:
                return out
            if name == "status":
                out.append(payload["state"])


class LifecycleTest(unittest.TestCase):
    def ended(self, worker):
        worker.join(TIMEOUT)
        self.assertFalse(worker.is_alive(), "startup did not return after the barrier was released")

    def test_stop_while_models_load(self):
        for engine, model_port in (("cascade", bridge.S2S_PORT), ("omni", bridge.OMNI_PORT)):
            with self.subTest(engine=engine):
                loading, release = threading.Event(), threading.Event()
                probed = False

                def port_open(port):
                    nonlocal probed
                    if port == model_port:
                        if not probed:
                            probed = True
                            return False
                        loading.set()
                        reached(release)
                    return True

                with Console([Connection(ready=True)], port_open=port_open, engine=engine) as console:
                    try:
                        self.assertEqual(console.post("start")["state"], "starting")
                        reached(loading)
                        [child] = console.children
                        self.assertIsNone(child.poll(), "the loader was not running before Stop")
                        self.assertEqual(console.post("stop")["state"], "stopped")
                        self.assertIsNotNone(child.poll(), "Stop left the loader running")
                        console.statuses()
                    finally:
                        release.set()
                    self.ended(console.workers[0])
                    print(f"{engine}: loader reaped, late connection attempts={console.connection_attempts}, "
                          f"microphone opens={len(console.capture)}, state={console.pipeline.status()['state']}")
                    self.assertEqual(console.connection_attempts, 0, "cancelled load attempted a connection")
                    self.assertEqual(len(console.children), 1, "cancelled load spawned another child")
                    self.assertEqual(console.capture, [], "cancelled load opened the microphone")
                    self.assertEqual(console.statuses(), [], "cancelled load published another status")

    def test_stop_while_connecting(self):
        late = Connection()
        with Console([late]) as console:
            self.assertEqual(console.post("start")["state"], "starting")
            reached(late.connecting)
            stopped = console.post("stop")
            self.assertEqual(stopped["state"], "stopped")
            self.assertFalse(stopped["stoppable"])
            console.statuses()
            late.release.set()
            self.ended(console.workers[0])
            states = console.statuses()
            print(f"Late connection: closed={late.closed.is_set()}, microphone opens={len(console.capture)}, "
                  f"status events after Stop={states}, state={console.pipeline.status()['state']}")
            self.assertEqual(console.capture, [], "cancelled connection opened the microphone")
            self.assertIsNone(console.pipeline.ws, "cancelled connection installed its socket")
            self.assertTrue(late.closed.is_set(), "cancelled connection leaked its socket")
            self.assertEqual(late.messages, [], "cancelled connection initialized a session")
            self.assertEqual(states, [], "cancelled connection published a status after Stop")

    def test_only_latest_overlapping_restart_takes_over(self):
        late, failed, latest = Connection(), Connection(fail=True), Connection(ready=True)
        with Console([late, failed, latest]) as console:
            console.post("restart")
            reached(late.connecting)
            console.post("restart")
            reached(failed.connecting)
            console.post("restart")
            reached(latest.connecting)
            self.ended(console.workers[2])
            states = console.statuses()
            self.assertEqual(states.count("running"), 1, "latest startup did not publish running exactly once")
            late.release.set()
            self.ended(console.workers[0])
            failed.release.set()
            self.ended(console.workers[1])
            states = console.statuses()
            print(f"Superseded success and failure: stale socket closed={late.closed.is_set()}, "
                  f"latest socket open={not latest.closed.is_set()}, microphone opens={len(console.capture)}, "
                  f"later status events={states}, state={console.pipeline.status()['state']}")
            self.assertIs(console.pipeline.ws, latest, "superseded startup replaced the current socket")
            self.assertTrue(late.closed.is_set(), "superseded startup leaked its socket")
            self.assertFalse(latest.closed.is_set(), "superseded startup closed the current socket")
            self.assertEqual(latest.messages, ["session.update"], "latest session was not initialized once")
            self.assertEqual(late.messages, [], "superseded startup initialized a session")
            self.assertEqual(len(console.capture), 1, "more than one startup opened the microphone")
            self.assertTrue(console.capture[0].active, "latest startup lost its microphone")
            self.assertEqual(states, [], "superseded startup published a status")
            self.assertEqual(console.pipeline.status()["state"], "running")


if __name__ == "__main__":
    unittest.main()

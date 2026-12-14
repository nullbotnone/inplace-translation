"""Code-review regression: evicted subtitle readers must not stay connected."""
import http.client
import json
import socket
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge


class SubtitleStreamTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(bridge, "subs", bridge.Fanout(bridge.subs.maxq)))
        self.enterContext(patch.object(bridge, "recent", []))
        self.enterContext(patch.object(bridge, "early_recent", {}))

    def start_server(self, handler=bridge.Handler):
        server = self.enterContext(bridge.ThreadingHTTPServer(("127.0.0.1", 0), handler))
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        return server.server_address

    def open_subtitles(self, address):
        connection = http.client.HTTPConnection(*address, timeout=2)
        self.addCleanup(connection.close)
        connection.request("GET", "/subs?client=listener")
        response = connection.getresponse()
        self.addCleanup(response.close)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "text/event-stream")
        return response

    def read_text(self, response):
        line = response.readline()
        self.assertTrue(line.startswith(b"data: "), line)
        self.assertEqual(response.readline(), b"\n")
        return json.loads(line.removeprefix(b"data: "))["text"]

    def test_evicted_response_ends_and_reconnect_receives_fresh_caption(self):
        paused, release = threading.Event(), threading.Event()

        class PausedFirstWrite(bridge.Handler):
            def setup(self):
                super().setup()
                write = self.wfile.write

                def pause_first_body_write(data):
                    # Let the first body write finish only after the live queue overflows.
                    if data.startswith(b"data: ") and not paused.is_set():
                        paused.set()
                        release.wait(5)
                    return write(data)

                self.wfile.write = pause_first_body_write

        welcome = "In the beginning was the Word."
        bridge.subtitle("out", welcome)
        address = self.start_server(PausedFirstWrite)
        response = self.open_subtitles(address)
        try:
            self.assertTrue(paused.wait(2), "the bridge never started writing subtitle history")
            for _ in range(bridge.subs.maxq + 2):
                bridge.caption("The light shines in the darkness.", None)
        finally:
            release.set()

        self.assertEqual(self.read_text(response), welcome)
        self.assertEqual(response.readline(), b"", "evicted response sent more data instead of EOF")
        print("GET /subs: 200 text/event-stream; history received; EOF after eviction", flush=True)

        reopened = self.open_subtitles(address)
        self.assertEqual(self.read_text(reopened), welcome)
        fresh = "The Word became flesh and lived among us."
        bridge.subtitle("out", fresh)
        self.assertEqual(self.read_text(reopened), fresh)
        print(f"GET /subs (reconnect): 200 text/event-stream; live caption: {fresh}", flush=True)

    def test_nonreading_peer_cannot_hold_subtitle_writer_open(self):
        class LocalStreamHandler(bridge.Handler):
            disable_nagle_algorithm = False  # The socket pair has no TCP options.

        verse = ("神愛世人，甚至將他的獨生子賜給他們，叫一切信他的，不至滅亡，反得永生。"
                 "因為神差他的兒子降世，不是要定世人的罪，乃是要叫世人因他得救。"
                 "信他的人，不被定罪；不信的人，罪已經定了，因為他不信神獨生子的名。")
        for line_id in range(8):
            bridge.early_caption(line_id, None, verse, verse)
        self.enterContext(patch.object(bridge, "SUBTITLE_WRITE_TIMEOUT_S", 0.25, create=True))
        writer, peer = socket.socketpair()
        with writer, peer, ThreadPoolExecutor(max_workers=1) as worker:
            # A small Unix-stream buffer gives real backpressure without TCP window autotuning.
            writer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024)
            peer.sendall(b"GET /subs HTTP/1.1\r\nHost: localhost\r\n\r\n")
            request = worker.submit(LocalStreamHandler, writer, None, None)
            try:
                request.result(timeout=2)
            except TimeoutError:
                self.fail("subtitle handler stayed open while the peer did not read")
            finally:
                peer.close()
                bridge.caption("The light shines in the darkness.", None)
        print("GET /subs: the server ended the stalled response while the peer was still open", flush=True)


if __name__ == "__main__":
    unittest.main()

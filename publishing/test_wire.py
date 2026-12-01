"""Use a real loopback server to exercise urllib's streaming and 308 behavior."""
import io
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
import unittest

from .wire import request


class WireTest(unittest.TestCase):
    def test_stream_and_resume_probe(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"success":true}')

            def do_PUT(self):
                seen.append(self.headers["Content-Range"])
                self.send_response(308)
                self.send_header("Range", "bytes=0-3")
                self.end_headers()

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = "http://127.0.0.1:%d/upload" % server.server_port
                uploaded = request("POST", url, headers={"Content-Length":"4"}, body=io.BytesIO(b"abcd"))
                self.assertEqual(uploaded[2], {"success":True})
                probed = request("PUT", url, headers={"Content-Length":"0", "Content-Range":"bytes */10"}, body=b"")
                self.assertEqual((probed[0], probed[1]["range"]), (308, "bytes=0-3"))
                self.assertEqual(seen, [b"abcd", "bytes */10"])
            finally:
                server.shutdown()
                worker.join()

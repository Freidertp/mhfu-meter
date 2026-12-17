import http.server
import threading
import unittest

from mhfu_meter.update import github as G


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path = self.path
        if path == "/ok":
            body = b"hello world"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Thing", "Value")
            self.end_headers()
            self.wfile.write(body)
        elif path == "/big":
            body = b"x" * 300000
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/cut":
            self.send_response(200)
            self.send_header("Content-Length", "100000")
            self.end_headers()
            self.wfile.write(b"abc")
            self.wfile.flush()
            self.connection.close()
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


class QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass


class UrllibHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = QuietServer(("127.0.0.1", 0), Handler)
        cls.t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.t.start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.t.join(5)

    def setUp(self):
        self.http = G.UrllibHttp(timeout=3)

    def test_get_returns_body_and_lowercased_headers(self):
        status, hdrs, body = self.http.get(self.base + "/ok", {"Accept": "x"})
        self.assertEqual((status, body), (200, b"hello world"))
        self.assertEqual(hdrs["x-thing"], "Value")

    def test_sink_receives_data_instead_of_body(self):
        got = []
        status, _, body = self.http.get(self.base + "/ok", {}, sink=got.append)
        self.assertEqual((status, body, b"".join(got)), (200, b"", b"hello world"))

    def test_error_status_is_returned_not_raised(self):
        status, hdrs, body = self.http.get(self.base + "/missing", {})
        self.assertEqual((status, body), (404, b""))
        self.assertIsInstance(hdrs, dict)

    def test_redirects_are_not_followed(self):
        status, hdrs, _ = self.http.get(self.base + "/redirect", {})
        self.assertEqual(status, 302)
        self.assertEqual(hdrs["location"], "/ok")

    def test_limit_caps_the_response(self):
        with self.assertRaises(G.UpdateError) as cm:
            self.http.get(self.base + "/big", {}, limit=1000)
        self.assertEqual(str(cm.exception), "response too large")
        status, _, body = self.http.get(self.base + "/big", {}, limit=1 << 20)
        self.assertEqual((status, len(body)), (200, 300000))

    def test_short_body_is_returned_for_the_caller_to_size_check(self):
        status, _, body = self.http.get(self.base + "/cut", {})
        self.assertEqual((status, body), (200, b"abc"))

    def test_read_error_mid_download_is_reported(self):
        class Resp:
            status = 200

            def __init__(self):
                self.headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                raise ConnectionResetError

        self.http.opener = type("O", (), {"open": lambda self, req, timeout: Resp()})()
        with self.assertRaises(G.UpdateError) as cm:
            self.http.get("https://example.invalid/x", {})
        self.assertIn("download interrupted (ConnectionResetError)", str(cm.exception))

    def test_unreachable_host_is_offline(self):
        probe = G.UrllibHttp(timeout=1)
        with self.assertRaises(G.UpdateError) as cm:
            probe.get("http://127.0.0.1:1/x", {})
        self.assertIn("offline", str(cm.exception))

    def test_bad_url_is_offline(self):
        with self.assertRaises(G.UpdateError) as cm:
            self.http.get("nonsense", {})
        self.assertIn("offline", str(cm.exception))


if __name__ == "__main__":
    unittest.main()

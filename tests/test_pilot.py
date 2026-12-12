"""Offline regression suite. No public DNS, Docker or display needed."""
import asyncio
from contextlib import contextmanager
import http.server
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import dns.message
import dns.rrset

from config import Profile, Rules, canonical, init, target
from network import Gateway, Resolver


@contextmanager
def serve(handler, tls=None):
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, args=(.03,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


class ProfileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        init(self.root)
        self.p = Profile(self.root)

    def test_rules(self):
        (self.root / "block.txt").write_text("bad.test # tracker\nРФ\n")
        (self.root / "allow.txt").write_text("safe.bad.test\n")
        init(self.root)
        rules = Rules(self.root)
        self.assertTrue(rules.denied("X.BAD.test."))
        self.assertTrue(rules.denied("xn--p1ai"))
        self.assertFalse(rules.denied("good.safe.bad.test"))
        self.assertFalse(rules.denied("notbad.test"))
        self.assertEqual(canonical("пример.рф"), "xn--e1afmkfd.xn--p1ai")

    def test_invalid_rules_stop(self):
        (self.root / "block.txt").write_text("# OK\n*.bad.test")
        with self.assertRaisesRegex(ValueError, "block.txt:2"):
            Profile(self.root)

    def test_search(self):
        base = "https://search.test/prefix/"
        self.assertEqual(target("ёж + &", base), base + "search?q=%D1%91%D0%B6+%2B+%26")
        self.assertEqual(target("?example.org", base), base + "search?q=example.org")
        self.assertEqual(target("example.org:8080/a", base), "https://example.org:8080/a")
        self.assertEqual(target("127.0.0.1:8888/", base), self.p.home)
        self.assertEqual(target("", base), base)

    def test_reject_schemes_and_credentials(self):
        for v in ("file:///tmp/x", "javascript:alert(1)", "data:text/html,x", "https://u:p@a.org",
                  "https://a.org:99999", "https://a.org\\path"):
            with self.subTest(v=v), self.assertRaises(ValueError):
                target(v, self.p.home)

    def test_invalid_doh(self):
        f = self.root / "config.toml"
        f.write_text(f.read_text().replace("https://", "http://"))
        with self.assertRaises(ValueError):
            Profile(self.root)

    def test_deny_before_dns(self):
        r = Resolver(self.p)
        with patch.object(r, "query", side_effect=AssertionError):
            for name in ("pixel.doubleclick.net", "127.0.0.1", "192.168.3.1", "::1", "host.local"):
                with self.assertRaises(PermissionError):
                    asyncio.run(r.addresses(name, 443))
            self.assertEqual(asyncio.run(r.addresses("127.0.0.1", 8888)), ["127.0.0.1"])
            self.assertEqual(r.stats["queries"], 0)

    def test_closed_on_dns_failure(self):
        r = Resolver(self.p)
        with patch.object(r, "query", side_effect=TimeoutError), patch(
                "socket.getaddrinfo", side_effect=AssertionError):
            with self.assertRaises(OSError):
                asyncio.run(r.addresses("missing.test", 443))
        self.assertEqual(r.stats["errors"], 2)

    def test_rebinding(self):
        r = Resolver(self.p)
        with patch.object(r, "query", return_value=(["127.0.0.1"], 1)):
            with self.assertRaises(PermissionError):
                asyncio.run(r.addresses("fake.test", 8888))

    def test_socks(self):
        with Gateway(self.p) as g:
            port = urlsplit(g.url).port
            with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                sock.sendall(b"\x05\x01\x00")
                self.assertEqual(sock.recv(2), b"\x05\x00")
                name = b"pixel.doubleclick.net"
                sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + b"\x01\xbb")
                self.assertEqual(sock.recv(10)[:2], b"\x05\x02")
            self.assertEqual(g.resolver.stats["queries"], 0)
            self.assertEqual(g.resolver.stats["blocked"], 1)

    def test_doh_tls(self):
        cert, key = self.root / "cert.pem", self.root / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=dns.test", "-addext", "subjectAltName=DNS:dns.test",
                        "-keyout", key, "-out", cert], check=True, capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        seen = []

        class Dns(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                q = dns.message.from_wire(self.rfile.read(int(self.headers["Content-Length"])))
                name = q.question[0].name
                seen.append((str(name), self.path, self.headers["Content-Type"]))
                answer = dns.message.make_response(q)
                if str(name) == "wrong.test.":
                    answer.id ^= 1
                answer.answer.append(dns.rrset.from_text(name, 30, "IN", "A", "93.184.216.34"))
                self.send_response(200)
                self.send_header("Content-Type", "application/dns-message")
                self.end_headers()
                self.wfile.write(answer.to_wire())

        with serve(Dns, tls) as port:
            self.p.ip = "127.0.0.1"
            self.p.ipv6 = False
            self.p.doh = urlsplit(f"https://dns.test:{port}/dns-query")
            r = Resolver(self.p)
            with self.assertRaises(ssl.SSLCertVerificationError):
                r.query("page.test", "A")
            r.tls.load_verify_locations(cafile=cert)
            with patch("socket.getaddrinfo", side_effect=AssertionError):
                for _ in range(2):
                    self.assertEqual(asyncio.run(r.addresses("page.test", 443)), ["93.184.216.34"])
                with self.assertRaises(OSError):
                    asyncio.run(r.addresses("wrong.test", 443))
            self.assertEqual(seen, [(s, "/dns-query", "application/dns-message")
                                    for s in ("page.test.", "wrong.test.")])

if __name__ == "__main__":
    unittest.main()

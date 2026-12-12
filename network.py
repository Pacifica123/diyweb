"""Loopback SOCKS5 CONNECT. TLS к сайту завершается в WPE."""
import asyncio
from collections import Counter
import http.client
import ipaddress
import socket
import ssl
import threading
import time

import dns.exception
import dns.flags
import dns.message
import dns.rcode

from config import canonical


class Resolver:
    def __init__(self, profile):
        self.p = profile
        self.tls = ssl.create_default_context()
        self.pending = {}
        self.cache = {}
        self.stats = Counter()
        self.last_error = ""

    def query(self, host, kind):
        url = self.p.doh
        question = dns.message.make_query(host + ".", kind)
        body = question.to_wire()
        conn = http.client.HTTPSConnection(url.hostname, url.port or 443,
                                           context=self.tls, timeout=6)
        family = socket.AF_INET6 if ":" in self.p.ip else socket.AF_INET
        # Numeric bootstrap only. Preserve the hostname for SNI, PKI and Host.
        with socket.socket(family, socket.SOCK_STREAM) as raw:
            raw.settimeout(6)
            raw.connect((self.p.ip, conn.port))
            with self.tls.wrap_socket(raw, server_hostname=url.hostname) as secure:
                conn.sock = secure
                path = (url.path or "/") + ("?" + url.query if url.query else "")
                conn.request("POST", path, body, {"Accept": "application/dns-message",
                             "Content-Type": "application/dns-message", "Connection": "close"})
                with conn.getresponse() as r:
                    if r.status != 200 or r.headers.get_content_type() != "application/dns-message":
                        raise OSError(f"DoH HTTP {r.status} / {r.headers.get_content_type()}")
                    wire = r.read(65536)
        if len(wire) > 65535:
            raise OSError("Слишком большой ответ DNS")
        answer = dns.message.from_wire(wire)
        if not question.is_response(answer) or answer.flags & dns.flags.TC:
            raise OSError("Неполный или чужой ответ DNS")
        if answer.rcode() != dns.rcode.NOERROR:
            raise OSError(dns.rcode.to_text(answer.rcode()))
        chain = answer.resolve_chaining()
        records = [str(ipaddress.ip_address(rr.address)) for rr in chain.answer or ()]
        return records, min(chain.minimum_ttl, 300)

    async def lookup(self, host, kind):
        key = (host, kind)
        expiry, result = self.cache.get(key, (0, []))
        if time.monotonic() < expiry:
            return result
        if key in self.pending:
            return await asyncio.shield(self.pending[key])

        async def fetch():
            self.stats["queries"] += 1
            try:
                ips, ttl = await asyncio.to_thread(self.query, host, kind)
                if ips and ttl:
                    if len(self.cache) >= 1024:
                        self.cache.pop(next(iter(self.cache)))
                    self.cache[key] = (time.monotonic() + ttl, ips)
                return ips
            except (OSError, ValueError, http.client.HTTPException, dns.exception.DNSException) as exc:
                self.last_error = str(exc) or type(exc).__name__
                self.stats["errors"] += 1
                return []
            finally:
                self.pending.pop(key, None)

        self.pending[key] = asyncio.create_task(fetch())
        return await asyncio.shield(self.pending[key])

    async def addresses(self, host, port):
        host = canonical(host)
        if self.p.rules.denied(host):
            self.stats["blocked"] += 1
            raise PermissionError("Домен в block.txt")
        try:
            ips = [str(ipaddress.ip_address(host))]
        except ValueError:
            if host == "localhost" or host.endswith((".localhost", ".local")) or "." not in host:
                raise PermissionError("Локальное имя")
            kinds = ["A", "AAAA"] if self.p.ipv6 else ["A"]
            responses = await asyncio.gather(*(self.lookup(host, k) for k in kinds))
            ips = [ip for group in responses for ip in group]
        if not ips:
            raise OSError("DoH не вернул адрес" + (f" ({self.last_error})" if self.last_error else ""))
        if (host, port) == (self.p.home_host, self.p.home_port) and host in ("127.0.0.1", "::1"):
            return ips
        public = []
        for ip in ips:
            addr = ipaddress.ip_address(ip)
            if addr.is_global and not addr.is_multicast and not addr.is_reserved:
                public.append(ip)
        if not public:
            raise PermissionError("Локальная сеть закрыта")
        return public


async def handshake(reader, writer):
    version, n = await reader.readexactly(2)
    if version != 5 or 0 not in await reader.readexactly(n):
        writer.write(b"\x05\xff")
        await writer.drain()
        raise ValueError("SOCKS5")
    writer.write(b"\x05\x00")
    await writer.drain()
    version, cmd, reserved, form = await reader.readexactly(4)
    if (version, cmd, reserved) != (5, 1, 0):
        raise ValueError("Только CONNECT")
    if form == 3:
        n = (await reader.readexactly(1))[0]
        host = (await reader.readexactly(n)).decode("ascii")
    elif form in (1, 4):
        host = str(ipaddress.ip_address(await reader.readexactly(4 if form == 1 else 16)))
    else:
        raise ValueError("ATYP")
    return host, int.from_bytes(await reader.readexactly(2), "big")


async def connect(ips, port):
    # Every candidate is a numeric IP. No hostname fallback.
    for ip in ips[:6]:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        try:
            return await asyncio.wait_for(asyncio.open_connection(ip, port, family=family), 4)
        except OSError:
            continue
    raise OSError("Нет доступного адреса")


async def relay(src, dst):
    while chunk := await asyncio.wait_for(src.read(65536), 300):
        dst.write(chunk)
        await asyncio.wait_for(dst.drain(), 60)
    if dst.can_write_eof():
        dst.write_eof()


class Gateway:
    def __init__(self, profile):
        self.resolver = Resolver(profile)
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, name="diyweb-socks", daemon=True)
        self.error = None
        self.active = set()

    async def handle(self, reader, writer):
        if len(self.active) >= 128:
            writer.close()
            return
        self.active.add(writer)
        peer = None
        tasks = []
        try:
            async with asyncio.timeout(25):
                host, port = await handshake(reader, writer)
                try:
                    ips = await self.resolver.addresses(host, port)
                    other, peer = await connect(ips, port)
                except (ValueError, OSError) as exc:
                    code = 2 if isinstance(exc, PermissionError) else 4
                    writer.write(bytes([5, code, 0, 1]) + bytes(6))
                    await writer.drain()
                    return
                writer.write(b"\x05\x00\x00\x01" + bytes(6))
                await writer.drain()
            self.resolver.stats["connected"] += 1
            tasks = [asyncio.create_task(relay(reader, peer)),
                     asyncio.create_task(relay(other, writer))]
            await asyncio.gather(*tasks)
        except (ValueError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            for task in tasks:
                task.cancel()
            if peer:
                peer.close()
            writer.close()
            self.active.discard(writer)

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        self.stop_event = asyncio.Event()
        async with await asyncio.start_server(self.handle, "127.0.0.1", 0) as server:
            self.url = "socks5://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            self.ready.set()
            await self.stop_event.wait()

    def run(self):
        try:
            asyncio.run(self.serve())
        except Exception as exc:
            self.error = exc
        finally:
            self.ready.set()

    def __enter__(self):
        self.thread.start()
        self.ready.wait()
        if self.error:
            raise self.error
        return self

    def __exit__(self, *args):
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.stop_event.set)
            self.thread.join(2)

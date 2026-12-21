"""Unprivileged launcher inside the transient pull unit. No TLS termination."""
import asyncio
import base64
import hmac
import ipaddress
import os
import re
import secrets
import socket
import struct
import sys
import time

REPORT = struct.Struct("!QQQQ")
RATE = 3 * 1024**2
CHUNK = 32 * 1024
MAX_TUNNELS = 48
HOST = re.compile(r"(?:[a-z0-9-]+\.ollama\.(?:ai|com)|"
                  r"[a-z0-9-]+(?:\.[a-z0-9-]+)?\.r2\.cloudflarestorage\.com)")


def destination(header, auth):
    lines = header.split(b"\r\n")
    match = re.fullmatch(rb"CONNECT ([A-Za-z0-9.-]{1,253}):443 HTTP/1\.[01]", lines[0])
    credentials = [value.strip() for line in lines[1:] for key, _, value in [line.partition(b":")]
                   if key.lower() == b"proxy-authorization"]
    if not match or len(credentials) != 1 or not hmac.compare_digest(credentials[0], auth):
        raise ValueError("Unauthorized tunnel")
    host = match[1].decode("ascii").lower()
    if not HOST.fullmatch(host):
        raise ValueError("Unapproved destination")
    return host


async def connect(host):
    # Check the resolved address and connect to that numeric address only.
    rows = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for family, _, _, _, addr in rows:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast:
            continue
        try:
            return await asyncio.wait_for(asyncio.open_connection(str(ip), 443, family=family), 5)
        except (OSError, asyncio.TimeoutError):
            continue
    raise OSError("No usable registry endpoint")


class Relay:
    def __init__(self):
        secret = secrets.token_hex(24)
        self.auth = b"Basic " + base64.b64encode(("pilot:" + secret).encode())
        self.url = "http://pilot:" + secret + "@127.0.0.1:"
        self.lock = asyncio.Lock()
        self.forwarded = self.active = self.denied = 0

    async def copy(self, reader, writer, incoming):
        while data := await reader.read(CHUNK):
            if incoming:
                # All concurrent parts share one budget. Never save idle credit.
                async with self.lock:
                    await asyncio.sleep(len(data) / RATE)
                    writer.write(data)
                    self.forwarded += len(data)
            else:
                writer.write(data)
            await writer.drain()

    async def tunnel(self, reader, writer):
        if self.active >= MAX_TUNNELS:
            writer.close()
            return
        self.active += 1
        remote = None
        tasks = []
        try:
            header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            host = destination(header, self.auth)
            source, remote = await asyncio.wait_for(connect(host), 15)
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            tasks = [asyncio.create_task(self.copy(reader, remote, False)),
                     asyncio.create_task(self.copy(source, writer, True))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            self.denied += 1
            writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
        except (OSError, asyncio.TimeoutError):
            if remote is None:
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
        finally:
            for task in tasks:
                task.cancel()
            writer.close()
            if remote is not None:
                remote.close()
            self.active -= 1
            await asyncio.gather(*tasks, return_exceptions=True)


async def run(binary, report):
    relay = Relay()
    server = await asyncio.start_server(relay.tunnel, "127.0.0.1", 0, limit=16384)
    url = relay.url + str(server.sockets[0].getsockname()[1])
    env = dict(os.environ, HTTPS_PROXY=url, https_proxy=url,
               NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
    async with server:
        fd = os.open(report, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            os.write(fd, REPORT.pack(os.getpid(), time.monotonic_ns(), 0, 0))
            proc = await asyncio.create_subprocess_exec(binary, "serve", env=env)
            while proc.returncode is None:
                try:
                    os.write(fd, REPORT.pack(os.getpid(), time.monotonic_ns(), relay.forwarded, relay.denied))
                except BlockingIOError:
                    pass
                await asyncio.sleep(.5)
            return proc.returncode
        finally:
            os.close(fd)


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Use the unprivileged pilot service")
    sys.exit(asyncio.run(run(*sys.argv[1:])))

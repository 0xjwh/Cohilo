"""Bounded, credential-free retrieval of public HTTPS source evidence."""

from datetime import datetime, timezone
import hashlib
import http.client
import ipaddress
from queue import Empty, Queue
import socket
import ssl
from threading import Event, Lock, Thread
import time
from urllib.parse import urljoin, urlsplit, urlunsplit


MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_DOWNLOAD_SECONDS = 30


class _DownloadControl:
    def __init__(self):
        self.stopped = Event()
        self.lock = Lock()
        self.connection = None
        self.deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS

    def check(self):
        if self.stopped.is_set() or time.monotonic() >= self.deadline:
            raise ValueError('The source download was cancelled or exceeded its time limit.')

    def attach(self, connection):
        with self.lock:
            self.check()
            self.connection = connection
            connection.control = self

    def stop(self):
        self.stopped.set()
        with self.lock:
            connection = self.connection
        if connection is not None:
            if connection.sock is not None:
                try:
                    connection.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            connection.close()


def source_url(value):
    if not isinstance(value, str) or len(value) > 8192 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError('Supply a valid public HTTPS source URL.')
    try:
        parsed = urlsplit(value)
        port = parsed.port
        host = (parsed.hostname or '').encode('idna').decode('ascii')
    except (ValueError, UnicodeError):
        raise ValueError('Supply a valid public HTTPS source URL.') from None
    if parsed.scheme != 'https' or not host or parsed.username is not None or parsed.password is not None or port not in (None, 443):
        raise ValueError('Source downloads require HTTPS on port 443 without embedded credentials.')
    authority = '[' + host + ']' if ':' in host else host
    return urlunsplit(('https', authority, parsed.path or '/', parsed.query, ''))


def public_address(host):
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError('The source hostname could not be resolved.') from None
    ips = list(dict.fromkeys(item[4][0] for item in addresses))
    parsed = [ipaddress.ip_address(ip) for ip in ips]
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in parsed):
        raise ValueError('Source downloads cannot access private or special-purpose network addresses.')
    return ips[0]


class _PinnedHTTPS(http.client.HTTPSConnection):
    """Connect to the validated IP while checking TLS against the original hostname."""

    def __init__(self, host, address):
        super().__init__(host, timeout=20, context=ssl.create_default_context())
        self.address = address
        self.control = None

    def connect(self):
        transport = socket.create_connection((self.address, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(transport, server_hostname=self.host)
            if self.control is not None:
                self.control.check()
        except BaseException:
            transport.close()
            self.close()
            raise


def _download(url, max_bytes, allowed_urls, control):
    """Return original bytes and provenance; never execute a download or send secrets."""
    if type(max_bytes) is not int or not 0 < max_bytes <= MAX_SOURCE_BYTES:
        raise ValueError('The source download size limit is invalid.')
    current = source_url(url)
    permitted = None if allowed_urls is None else frozenset(source_url(item) for item in allowed_urls)
    for _ in range(5):
        control.check()
        if permitted is not None and current not in permitted:
            raise ValueError('This source URL or redirect is outside the approved forecast page list.')
        parsed = urlsplit(current)
        address = public_address(parsed.hostname)
        control.check()
        connection = _PinnedHTTPS(parsed.hostname, address)
        control.attach(connection)
        try:
            connection.connect()
            # A cancelled transport cannot silently reconnect during request().
            connection.auto_open = 0
            control.check()
            path = parsed.path + ('?' + parsed.query if parsed.query else '')
            connection.request('GET', path, headers={
                'Accept': '*/*', 'Accept-Encoding': 'identity',
                'User-Agent': 'ResearchWorkspace/1.0 (source evidence retrieval)',
            })
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader('Location')
                if not location:
                    raise ValueError('The source returned an invalid redirect.')
                current = source_url(urljoin(current, location))
                continue
            if response.status != 200:
                raise ValueError('The source returned HTTP ' + str(response.status) + '.')
            content_length = response.getheader('Content-Length')
            if content_length is not None:
                try:
                    size = int(content_length)
                except ValueError:
                    raise ValueError('The source returned an invalid content length.') from None
                if not 0 <= size <= max_bytes:
                    raise ValueError('The source exceeds the evidence download size limit.')
            chunks, received = [], 0
            while True:
                control.check()
                remaining = control.deadline - time.monotonic()
                if connection.sock is not None:
                    connection.sock.settimeout(min(5, remaining))
                chunk = response.read1(min(64 * 1024, max_bytes + 1 - received))
                if not chunk:
                    break
                received += len(chunk)
                if received > max_bytes:
                    raise ValueError('The source exceeds the evidence download size limit.')
                chunks.append(chunk)
            content = b''.join(chunks)
            if content_length is not None and len(content) != size:
                raise ValueError('The source download ended before its declared content length.')
            metadata = {
                'url': current, 'size': len(content),
                'sha256': hashlib.sha256(content).hexdigest(),
                'content_type': (response.getheader('Content-Type') or '')[:300],
                'content_encoding': (response.getheader('Content-Encoding') or 'identity')[:100],
                'retrieved_at': datetime.now(timezone.utc).isoformat(),
                'method': 'public_https_download',
            }
            return content, metadata
        except (OSError, http.client.HTTPException):
            raise ValueError('The source could not be downloaded using a verified HTTPS connection.') from None
        finally:
            connection.close()
    raise ValueError('The source exceeded the redirect limit.')


def fetch_public_source(url, max_bytes=MAX_SOURCE_BYTES, *, allowed_urls=None, checkpoint=None):
    """Bound DNS, headers, redirects and body together; cancel without writing a result."""
    control = _DownloadControl()
    result = Queue(maxsize=1)

    def operation():
        try:
            result.put((True, _download(url, max_bytes, allowed_urls, control)))
        except Exception as error:
            result.put((False, error))

    if checkpoint is not None:
        checkpoint()
    thread = Thread(target=operation, daemon=True, name='source-download')
    thread.start()
    try:
        while True:
            control.check()
            if checkpoint is not None:
                checkpoint()
            try:
                succeeded, value = result.get(timeout=0.05)
            except Empty:
                continue
            if checkpoint is not None:
                checkpoint()
            if not succeeded:
                raise value
            return value
    finally:
        control.stop()

"""Source retrieval checks use synthetic responses and never access the network."""

from unittest import TestCase
from unittest.mock import Mock, patch
from threading import Event
import time

from research_workspace import agent_api_fetch as fetch


class FetchTests(TestCase):
    def test_rejects_private_dns_and_mixed_public_private_answers(self):
        for ips in (['127.0.0.1'], ['10.0.0.1'], ['169.254.169.254'], ['::1'],
                    ['224.0.0.1'], ['ff02::1'], ['8.8.8.8', '192.168.1.2']):
            answers = [(0, 0, 0, '', (ip, 443)) for ip in ips]
            with self.subTest(ips=ips), patch.object(fetch.socket, 'getaddrinfo', return_value=answers):
                with self.assertRaisesRegex(ValueError, 'private'):
                    fetch.public_address('example.com')

    def test_rejects_protocol_credentials_ports_and_controls(self):
        for url in ('http://example.com', 'file:///etc/passwd', 'https://user:pass@example.com',
                    'https://example.com:8443/', 'https://example.com/\r\nAuthorization:secret'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                fetch.source_url(url)

    def response(self, status=200, body=b'source', headers=None):
        response = Mock(status=status)
        response.getheader.side_effect = (headers or {}).get
        response.read1.side_effect = [body, b'']
        return response

    def test_returns_original_bytes_and_provenance_without_auth_headers(self):
        with patch.object(fetch, 'public_address', return_value='8.8.8.8'), patch.object(fetch, '_PinnedHTTPS') as connection:
            connection.return_value.getresponse.return_value = self.response(body=b'original PDF bytes')
            content, metadata = fetch.fetch_public_source('https://example.com/evidence.pdf')
            self.assertEqual(content, b'original PDF bytes')
            self.assertEqual(metadata['size'], len(content))
            self.assertEqual(metadata['method'], 'public_https_download')
            headers = connection.return_value.request.call_args.kwargs['headers']
            self.assertNotIn('Authorization', headers)
            self.assertNotIn('Cookie', headers)
            connection.assert_called_once_with('example.com', '8.8.8.8')
            self.assertTrue(connection.return_value.close.called)

    def test_redirect_policy_is_checked_before_connecting_to_destination(self):
        url = 'https://example.com/approved'
        with patch.object(fetch, 'public_address', return_value='8.8.8.8') as resolve, patch.object(fetch, '_PinnedHTTPS') as connection:
            connection.return_value.getresponse.return_value = self.response(302, headers={'Location': '/unlisted'})
            with self.assertRaisesRegex(ValueError, 'approved'):
                fetch.fetch_public_source(url, allowed_urls={url})
            self.assertEqual(resolve.call_count, 1)

    def test_redirect_to_private_address_and_oversize_body_fail(self):
        with patch.object(fetch, 'public_address', side_effect=['8.8.8.8', ValueError('private')]), patch.object(fetch, '_PinnedHTTPS') as connection:
            connection.return_value.getresponse.return_value = self.response(302, headers={'Location': 'https://127.0.0.1/'})
            with self.assertRaisesRegex(ValueError, 'private'):
                fetch.fetch_public_source('https://example.com/')
        with patch.object(fetch, 'public_address', return_value='8.8.8.8'), patch.object(fetch, '_PinnedHTTPS') as connection:
            connection.return_value.getresponse.return_value = self.response(body=b'12345')
            with self.assertRaisesRegex(ValueError, 'size limit'):
                fetch.fetch_public_source('https://example.com/', max_bytes=4)

    def test_https_socket_is_pinned_and_certificate_uses_hostname(self):
        transport = Mock()
        context = Mock()
        with patch.object(fetch.ssl, 'create_default_context', return_value=context), patch.object(fetch.socket, 'create_connection', return_value=transport) as connect:
            connection = fetch._PinnedHTTPS('example.com', '8.8.8.8')
            connection.connect()
            connect.assert_called_once_with(('8.8.8.8', 443), timeout=20)
            context.wrap_socket.assert_called_once_with(transport, server_hostname='example.com')

    def test_truncated_source_is_not_published_as_complete(self):
        with patch.object(fetch, 'public_address', return_value='8.8.8.8'), patch.object(fetch, '_PinnedHTTPS') as connection:
            connection.return_value.getresponse.return_value = self.response(body=b'short', headers={'Content-Length': '100'})
            with self.assertRaisesRegex(ValueError, 'declared content length'):
                fetch.fetch_public_source('https://example.com/')

    def test_total_deadline_bounds_slow_headers(self):
        stopped = Event()
        with patch.object(fetch, 'MAX_DOWNLOAD_SECONDS', 0.05), patch.object(fetch, 'public_address', return_value='8.8.8.8'), patch.object(fetch, '_PinnedHTTPS') as connection:
            connection.return_value.getresponse.side_effect = lambda: (stopped.wait(1), self.response())[1]
            connection.return_value.close.side_effect = stopped.set
            start = time.monotonic()
            with self.assertRaisesRegex(ValueError, 'time limit'):
                fetch.fetch_public_source('https://example.com/')
            self.assertLess(time.monotonic() - start, 0.5)
            self.assertTrue(stopped.is_set())

    def test_cancellation_during_dns_cannot_later_send_a_request(self):
        entered, released = Event(), Event()
        def resolve(host):
            entered.set()
            released.wait(1)
            return '8.8.8.8'
        def checkpoint():
            if entered.is_set():
                raise RuntimeError('Job cancelled')
        with patch.object(fetch, 'public_address', side_effect=resolve), patch.object(fetch, '_PinnedHTTPS') as connection:
            try:
                with self.assertRaisesRegex(RuntimeError, 'Job cancelled'):
                    fetch.fetch_public_source('https://example.com/', checkpoint=checkpoint)
            finally:
                released.set()
            time.sleep(0.03)
            connection.assert_not_called()

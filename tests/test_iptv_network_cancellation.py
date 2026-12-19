from __future__ import annotations

import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from krai_player.core.iptv import IPTVCancelled, IPTVError, fetch_text


class _SlowHTTPFixture:
    def __init__(self, *, interval=0.1, body=b"x" * 100):
        self.interval = interval
        self.body = body
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                return

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(owner.body)))
                self.end_headers()
                try:
                    for byte in owner.body:
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        time.sleep(owner.interval)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/slow"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def test_fetch_text_enforces_total_deadline_even_when_server_trickles_bytes():
    with _SlowHTTPFixture(interval=0.08) as fixture:
        started = time.monotonic()
        with pytest.raises(IPTVError, match="общее время ожидания"):
            fetch_text(
                fixture.url,
                max_bytes=1024,
                timeout=2.0,
                read_timeout=0.4,
                total_timeout=0.45,
            )
        assert time.monotonic() - started < 1.25


def test_fetch_text_reports_inactivity_timeout_for_stalled_server():
    with _SlowHTTPFixture(interval=0.5) as fixture:
        started = time.monotonic()
        with pytest.raises(IPTVError, match="не передавал данные"):
            fetch_text(
                fixture.url,
                max_bytes=1024,
                timeout=2.0,
                read_timeout=0.12,
                total_timeout=2.0,
            )
        assert time.monotonic() - started < 1.0


def test_fetch_text_closes_active_response_and_returns_cancelled():
    with _SlowHTTPFixture(interval=0.3) as fixture:
        cancel_event = threading.Event()
        response_ready = threading.Event()
        response_holder = []
        outcome = queue.Queue()

        def response_callback(response):
            if response is not None:
                response_holder.append(response)
                response_ready.set()

        def download():
            try:
                fetch_text(
                    fixture.url,
                    max_bytes=1024,
                    timeout=2.0,
                    read_timeout=0.2,
                    total_timeout=4.0,
                    cancel_event=cancel_event,
                    response_callback=response_callback,
                )
            except Exception as exc:
                outcome.put(exc)

        thread = threading.Thread(target=download, daemon=True)
        thread.start()
        assert response_ready.wait(1.0)
        cancel_event.set()
        response_holder[0].close()
        thread.join(timeout=1.5)

        assert not thread.is_alive()
        result = outcome.get_nowait()
        assert isinstance(result, IPTVCancelled)


def test_fetch_text_handles_unavailable_server_without_hanging():
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_address[1]
    server.server_close()
    started = time.monotonic()
    with pytest.raises(IPTVError, match="Не удалось загрузить источник"):
        fetch_text(f"http://127.0.0.1:{port}/missing", max_bytes=1024, timeout=0.35)
    assert time.monotonic() - started < 1.5

"""Two-way window/server lifecycle coordinator for Music Magnet.

- Tracks active UI clients connected to `/api/events`.
- When the last UI window closes, waits a brief grace period (so F5 reloads
  never trigger a false shutdown) and cleanly exits Uvicorn with exit code 0
  (avoiding Windows cmd.exe 'Terminate batch job (Y/N)?' prompts).
"""

from __future__ import annotations

import os
import threading
from typing import Any


class ServerLifecycle:
    """Coordinates graceful shutdown between the Music Magnet app window and Uvicorn."""

    def __init__(self, *, allow_auto_shutdown: bool = True, cancel_event: threading.Event | None = None) -> None:
        self.allow_auto_shutdown = allow_auto_shutdown
        self.cancel_event = cancel_event
        self._lock = threading.Lock()
        self._active_clients = 0
        self._had_client = False
        self._shutdown_requested = False
        self._shutdown_timer: threading.Timer | None = None
        self._server_ref: Any = None

    def register_server(self, server: Any) -> None:
        with self._lock:
            self._server_ref = server

    def is_shutting_down(self) -> bool:
        with self._lock:
            return self._shutdown_requested

    def on_client_connect(self) -> int:
        with self._lock:
            self._active_clients += 1
            self._had_client = True
            if self._shutdown_timer is not None:
                self._shutdown_timer.cancel()
                self._shutdown_timer = None
            return self._active_clients

    def on_client_disconnect(self, grace_seconds: float = 3.5) -> int:
        with self._lock:
            self._active_clients = max(0, self._active_clients - 1)
            if (
                self.allow_auto_shutdown
                and self._had_client
                and self._active_clients == 0
                and not self._shutdown_requested
            ):
                self._schedule_timer_locked(grace_seconds)
            return self._active_clients

    def schedule_shutdown(self, grace_seconds: float = 1.5) -> bool:
        if not self.allow_auto_shutdown:
            return False
        with self._lock:
            if self._shutdown_requested:
                return False
            self._schedule_timer_locked(grace_seconds)
            return True

    def _schedule_timer_locked(self, grace_seconds: float) -> None:
        if self._shutdown_timer is not None:
            self._shutdown_timer.cancel()
        t = threading.Timer(grace_seconds, self._shutdown_if_idle)
        t.daemon = True
        t.start()
        self._shutdown_timer = t

    def _shutdown_if_idle(self) -> None:
        with self._lock:
            if self._active_clients > 0 or self._shutdown_requested:
                return
        self.trigger_shutdown()

    def trigger_shutdown(self) -> None:
        with self._lock:
            if self._shutdown_requested:
                return
            self._shutdown_requested = True
            if self._shutdown_timer is not None:
                self._shutdown_timer.cancel()
                self._shutdown_timer = None
            server = self._server_ref

        if self.cancel_event is not None:
            self.cancel_event.set()

        print("Music Magnet window closed — shutting down local engine...", flush=True)
        if server is not None:
            server.should_exit = True

            def _force_exit() -> None:
                os._exit(0)

            fallback = threading.Timer(3.0, _force_exit)
            fallback.daemon = True
            fallback.start()

# SPDX-License-Identifier: GPL-3.0-only
"""Discord Rich Presence on a background thread. Every failure is silent."""

import queue
import threading

APP_ID = "1383809366460989490"
IMAGE = "yanix_logo"


class Presence:
    def __init__(self):
        self._queue = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def set(self, state):
        """Show `state`; None clears and disconnects."""
        self._queue.put(state)

    def _run(self):
        client = None
        while True:
            state = self._queue.get()
            try:
                if state is None:
                    if client:
                        client.clear()
                        client.close()
                        client = None
                    continue
                if not client:
                    from pypresence import Presence as Client
                    client = Client(APP_ID)
                    client.connect()
                client.update(details=state, large_image=IMAGE)
            except Exception:  # optional feature: Discord closed, no pypresence, ...
                client = None

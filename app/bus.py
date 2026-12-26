"""Thread-safe fan-out of small JSON messages to browsers over server-sent events."""
import asyncio
import json

_loop = None
_subs = set()


def bind(loop):
    global _loop
    _loop = loop


def subscribe():
    q = asyncio.Queue(maxsize=200)
    _subs.add(q)
    return q


def unsubscribe(q):
    _subs.discard(q)


def alive(q):
    return q in _subs


def _push(data):
    for q in list(_subs):
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            _subs.discard(q)  # stalled client; EventSource reconnects and reloads


def publish(kind, **payload):
    if _loop and not _loop.is_closed():
        _loop.call_soon_threadsafe(_push, json.dumps({"kind": kind, **payload}))

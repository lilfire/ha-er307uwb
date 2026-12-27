"""Websocket client for the ER307UWB bridge agent."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
from typing import Any

import aiohttp

from .const import BRIDGE_PROTOCOL_VERSION, WS_PATH

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 10
BACKOFF_MIN = 2
BACKOFF_MAX = 60


class CannotConnect(Exception):
    """The bridge could not be reached."""


class AuthFailed(Exception):
    """The bridge rejected our token (or is paired with someone else)."""


def _url(host: str, port: int) -> str:
    return f"http://{host}:{port}{WS_PATH}"


async def _handshake(
    ws: aiohttp.ClientWebSocketResponse, token: str | None
) -> dict[str, Any]:
    await ws.send_json({"type": "hello", "token": token, "protocol": BRIDGE_PROTOCOL_VERSION})
    msg = await ws.receive(timeout=CONNECT_TIMEOUT)
    if msg.type != aiohttp.WSMsgType.TEXT:
        raise CannotConnect(f"unexpected reply {msg.type}")
    data = json.loads(msg.data)
    if data.get("type") == "error":
        if data.get("code") == "unauthorized":
            raise AuthFailed
        raise CannotConnect(data.get("code"))
    if data.get("type") != "welcome":
        raise CannotConnect(f"unexpected message {data.get('type')}")
    return data


async def async_pair(
    session: aiohttp.ClientSession, host: str, port: int, token: str | None = None
) -> dict[str, Any]:
    """Connect once and return the welcome message (contains token when newly paired)."""
    try:
        async with session.ws_connect(
            _url(host, port), timeout=aiohttp.ClientWSTimeout(ws_receive=CONNECT_TIMEOUT)
        ) as ws:
            return await _handshake(ws, token)
    except AuthFailed:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
        raise CannotConnect(str(err)) from err


class BridgeClient:
    """Keeps a websocket to the bridge open, reconnecting with backoff."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        token: str,
        *,
        on_message: Callable[[dict[str, Any]], None],
        on_connection: Callable[[bool], None],
        on_auth_failed: Callable[[], None],
        hello_payload: Callable[[], dict[str, Any]],
    ) -> None:
        self._session = session
        self.host = host
        self.port = port
        self._token = token
        self._on_message = on_message
        self._on_connection = on_connection
        self._on_auth_failed = on_auth_failed
        self._hello_payload = hello_payload
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._stopped = False

    async def send(self, payload: dict[str, Any]) -> None:
        if self._ws is not None and not self._ws.closed:
            await self._ws.send_json(payload)

    async def stop(self) -> None:
        self._stopped = True
        if self._ws is not None:
            await self._ws.close()

    async def run(self) -> None:
        backoff = BACKOFF_MIN
        while not self._stopped:
            try:
                async with self._session.ws_connect(
                    _url(self.host, self.port), heartbeat=30
                ) as ws:
                    self._ws = ws
                    await _handshake(ws, self._token)
                    _LOGGER.info("connected to bridge %s:%s", self.host, self.port)
                    backoff = BACKOFF_MIN
                    self._on_connection(True)
                    await ws.send_json(self._hello_payload())
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                self._on_message(json.loads(msg.data))
                            except Exception:  # noqa: BLE001
                                _LOGGER.exception("error handling bridge message")
                        elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED):
                            break
            except AuthFailed:
                _LOGGER.error("bridge %s rejected our token; re-pairing needed", self.host)
                self._ws = None
                self._on_connection(False)
                self._on_auth_failed()
                return
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, CannotConnect, ValueError) as err:
                _LOGGER.debug("bridge %s unavailable: %s", self.host, err)
            finally:
                if self._ws is not None:
                    self._ws = None
                    self._on_connection(False)
            if self._stopped:
                return
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_MAX)

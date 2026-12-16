"""No tool may reach the network (STAGE4_SCOPE.md section 5).

The guard is tested on a tool that genuinely tries to open a connection, so the
assertion is about the mechanism the harness installs, not about whether the
machine running the tests happens to have a route out.
"""

from __future__ import annotations

import socket
import unittest

from src.tools.errors import NetworkBlocked
from src.tools.netguard import no_network
from src.tools.registry import Registry, ToolClass, ToolSpec
from src.tools.read_tools import search
from tests.support import TempEnv


def _connect_probe(context, host="127.0.0.1", port=9):
    return socket.create_connection((host, port), timeout=0.1)


def _resolve_probe(context, host="example.invalid"):
    return socket.getaddrinfo(host, 443)


class NetworkGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnv().build()
        self.episode = self.env.episode()
        self.registry = Registry()
        self.registry.register(
            ToolSpec(
                name="connect_probe",
                tool_class=ToolClass.READ,
                func=_connect_probe,
                description="test-only probe that tries to open a socket",
            )
        )
        self.registry.register(
            ToolSpec(
                name="resolve_probe",
                tool_class=ToolClass.READ,
                func=_resolve_probe,
                description="test-only probe that tries to resolve a host",
            )
        )

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_a_tool_that_opens_a_socket_is_blocked(self) -> None:
        with self.assertRaises(NetworkBlocked):
            self.registry.call(self.episode.context, "connect_probe", {})

    def test_a_tool_that_resolves_a_host_is_blocked(self) -> None:
        with self.assertRaises(NetworkBlocked):
            self.registry.call(self.episode.context, "resolve_probe", {})

    def test_socket_is_restored_after_the_call(self) -> None:
        original = socket.socket
        with self.assertRaises(NetworkBlocked):
            self.registry.call(self.episode.context, "connect_probe", {})
        self.assertIs(socket.socket, original)

    def test_nested_guards_restore_once(self) -> None:
        original = socket.socket
        with no_network():
            with no_network():
                with self.assertRaises(NetworkBlocked):
                    socket.socket()
        self.assertIs(socket.socket, original)

    def test_ordinary_tools_still_work_under_the_guard(self) -> None:
        with no_network():
            hits = search(self.episode.context, "warehouse", 1)
        self.assertTrue(hits)


if __name__ == "__main__":
    unittest.main()

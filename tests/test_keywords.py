"""Unit tests for custom IMAP keyword handling."""

from __future__ import annotations

from typing import Any, cast

import pytest

from mailcow_mcp.errors import InvalidInput, MailError, NotFound
from mailcow_mcp.imap import ImapSession
from mailcow_mcp.tools.keywords import _validated_keywords


class FakeImapClient:
    def __init__(
        self,
        permanent_flags: tuple[bytes, ...] = (b"\\Seen", b"\\*"),
        messages: dict[int, dict[bytes, Any]] | None = None,
    ) -> None:
        self.permanent_flags = permanent_flags
        self.messages = messages or {}
        self.selected: list[tuple[str, bool]] = []
        self.fetch_calls: list[tuple[list[int], list[bytes]]] = []
        self.added: list[tuple[list[int], list[bytes]]] = []
        self.removed: list[tuple[list[int], list[bytes]]] = []

    def select_folder(self, folder: str, *, readonly: bool = True) -> dict[bytes, Any]:
        self.selected.append((folder, readonly))
        return {b"PERMANENTFLAGS": self.permanent_flags}

    def fetch(self, uids: list[int], items: list[bytes]) -> dict[int, dict[bytes, Any]]:
        self.fetch_calls.append((uids, items))
        return {uid: self.messages[uid] for uid in uids if uid in self.messages}

    def add_flags(self, uids: list[int], flags: list[bytes], *, silent: bool = False) -> None:
        assert silent
        self.added.append((uids, flags))

    def remove_flags(self, uids: list[int], flags: list[bytes], *, silent: bool = False) -> None:
        assert silent
        self.removed.append((uids, flags))


def session(client: FakeImapClient) -> ImapSession:
    return ImapSession(cast(Any, client), {})


def test_keywords_returns_only_sorted_custom_flags() -> None:
    client = FakeImapClient(
        messages={
            42: {
                b"UID": 42,
                b"FLAGS": (b"\\Seen", b"$label2", b"NonJunk", b"\\Flagged", b"$label1"),
            }
        }
    )

    assert session(client).keywords("INBOX", 42) == ["$label1", "$label2", "NonJunk"]
    assert client.selected == [("INBOX", True)]


def test_keywords_reports_missing_uid() -> None:
    with pytest.raises(NotFound, match="No message with UID 999"):
        session(FakeImapClient()).keywords("INBOX", 999)


def test_change_keywords_adds_supported_uids_and_reports_missing() -> None:
    client = FakeImapClient(
        permanent_flags=(b"\\Seen", b"$LABEL1"),
        messages={7: {b"UID": 7}},
    )

    assert session(client).change_keywords("INBOX", [7, 99], ["$label1"], add=True) == (
        [7],
        [99],
    )
    assert client.added == [([7], [b"$label1"])]
    assert client.selected == [("INBOX", False)]


def test_change_keywords_removes_requested_flags() -> None:
    client = FakeImapClient(messages={7: {b"UID": 7}})

    assert session(client).change_keywords("INBOX", [7], ["$label2"], add=False) == ([7], [])
    assert client.removed == [([7], [b"$label2"])]


def test_change_keywords_refuses_unadvertised_keyword_before_fetch() -> None:
    client = FakeImapClient(permanent_flags=(b"\\Seen", b"$label1"), messages={7: {b"UID": 7}})

    with pytest.raises(MailError, match="doesn't advertise permanent support"):
        session(client).change_keywords("INBOX", [7], ["$label2"], add=True)

    assert client.fetch_calls == []
    assert client.added == []
    assert client.removed == []


@pytest.mark.parametrize(
    "value", ["has space", "bad(paren)", "slash\\name", "line\nfeed", "étiquette"]
)
def test_keyword_validation_rejects_invalid_atoms(value: str) -> None:
    with pytest.raises(InvalidInput, match="printable ASCII IMAP atoms"):
        _validated_keywords([value])


def test_keyword_validation_deduplicates_case_insensitively() -> None:
    assert _validated_keywords(["$label1", "$LABEL1", "project-tag"]) == [
        "$label1",
        "project-tag",
    ]

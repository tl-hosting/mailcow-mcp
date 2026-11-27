"""Custom IMAP keywords against a real Dovecot server."""

from __future__ import annotations

import imaplib
import time
import uuid
from collections.abc import Iterator
from email.message import EmailMessage
from email.policy import default as default_policy

import pytest

from conftest import Harness, McpSession, ToolFailed, app_config, make_harness
from mailserver_fixture import ALICE, MailServer

pytestmark = pytest.mark.integration


@pytest.fixture
def server(mailserver: MailServer) -> Iterator[Harness]:
    yield from make_harness(app_config(**mailserver.env()), real_login=True)


@pytest.fixture
def alice(server: Harness) -> McpSession:
    return server.session(*ALICE)


def append_message(mailserver: MailServer, *, flags: str = "") -> int:
    msg = EmailMessage(policy=default_policy)
    msg["From"] = "Bob <bob@example.test>"
    msg["To"] = "alice@example.test"
    msg["Subject"] = "Keyword test"
    msg["Message-ID"] = f"<{uuid.uuid4().hex}@example.test>"
    msg.set_content("Test custom IMAP keywords")

    conn = mailserver.imap(ALICE)
    try:
        typ, data = conn.append(
            '"INBOX"', flags, imaplib.Time2Internaldate(time.time()), msg.as_bytes()
        )
        assert typ == "OK", data
        return int(data[0].decode().split("APPENDUID ")[1].split()[1].rstrip("]"))
    finally:
        conn.logout()


def imap_flags(mailserver: MailServer, uid: int) -> str:
    conn = mailserver.imap(ALICE)
    try:
        conn.select('"INBOX"', readonly=True)
        _, data = conn.uid("FETCH", str(uid), "(FLAGS)")
        assert isinstance(data[0], bytes), f"no message {uid} in INBOX"
        return data[0].decode()
    finally:
        conn.logout()


def test_keyword_tools(alice: McpSession, mailserver: MailServer) -> None:
    uid = append_message(mailserver, flags="(\\Seen)")

    added = alice.call(
        "add_message_keywords",
        folder="INBOX",
        uids=[uid, 999999],
        keywords=["$label2", "$label3"],
    )
    assert added["updated"] == [uid] and added["not_found"] == [999999]
    assert alice.call("get_message_keywords", folder="inbox", uid=uid)["keywords"] == [
        "$label2",
        "$label3",
    ]
    assert "\\Seen" in imap_flags(mailserver, uid)

    removed = alice.call(
        "remove_message_keywords", folder="INBOX", uids=[uid], keywords=["$label2"]
    )
    assert removed["updated"] == [uid] and removed["not_found"] == []
    assert alice.call("get_message_keywords", folder="INBOX", uid=uid)["keywords"] == ["$label3"]
    flags = imap_flags(mailserver, uid)
    assert "\\Seen" in flags and "$label2" not in flags and "$label3" in flags

    with pytest.raises(ToolFailed, match="No message with UID"):
        alice.call("get_message_keywords", folder="INBOX", uid=999999)

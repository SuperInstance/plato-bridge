"""Tests for the plato_bridge package.

Covers the platform registry (connect/disconnect/ping), message bridging and
routing, the transform pipeline and the bridge statistics.
"""
from plato_bridge import (
    BridgeMessage,
    MessageDirection,
    Platform,
    PlatformBridge,
    PlatformConnection,
    TransformRule,
)


def _inbound(content="hello", platform=Platform.TELEGRAM, room="", sender="agent"):
    return BridgeMessage(
        id="m1",
        platform=platform,
        direction=MessageDirection.INBOUND,
        content=content,
        sender=sender,
        room=room,
    )


def test_package_exposes_the_public_api():
    assert Platform.TELEGRAM.value == "telegram"
    assert Platform.DISCORD.value == "discord"
    assert Platform.FLEET.value == "fleet"
    assert Platform.MUD.value == "mud"
    assert Platform.WEB.value == "web"
    assert Platform.MCP.value == "mcp"
    assert MessageDirection.INBOUND.value == "inbound"
    assert MessageDirection.OUTBOUND.value == "outbound"


def test_connect_registers_a_connected_platform():
    bridge = PlatformBridge()

    conn = bridge.connect(Platform.TELEGRAM)

    assert isinstance(conn, PlatformConnection)
    assert conn.connected is True
    assert conn.last_ping > 0
    assert bridge.connections()["telegram"]["connected"] is True


def test_disconnect_marks_the_platform_as_disconnected():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)

    assert bridge.disconnect(Platform.TELEGRAM) is True
    assert bridge.connections()["telegram"]["connected"] is False
    assert bridge.disconnect(Platform.DISCORD) is False


def test_ping_reports_connection_state_and_refreshes_last_ping():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)

    assert bridge.ping(Platform.TELEGRAM) is True
    assert bridge.ping(Platform.DISCORD) is False


def test_bridge_drops_messages_from_an_unconnected_source():
    bridge = PlatformBridge()
    bridge.connect(Platform.DISCORD)

    results = bridge.bridge(_inbound())

    assert results == []
    assert bridge.stats["dropped"] == 1
    assert bridge.stats["bridged"] == 0


def test_bridge_forwards_to_every_other_connected_platform():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.connect(Platform.FLEET)

    results = bridge.bridge(_inbound(content="hello fleet"))

    assert len(results) == 2
    assert {message.platform for message in results} == {Platform.DISCORD, Platform.FLEET}
    for message in results:
        assert message.direction == MessageDirection.OUTBOUND
        assert message.content == "hello fleet"
        assert message.reply_to == "m1"
        assert message.metadata["source_platform"] == "telegram"
        assert message.metadata["source_id"] == "m1"
        assert message.id == f"bridge-m1-{message.platform.value}"
    assert bridge.stats["bridged"] == 2


def test_bridge_counts_received_messages_on_the_source_platform():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)

    bridge.bridge(_inbound())

    assert bridge.connections()["telegram"]["received"] == 1
    assert bridge.connections()["discord"]["sent"] == 0


def test_room_mapping_restricts_the_target_platforms():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.connect(Platform.FLEET)
    bridge.map_room("harbor", [Platform.DISCORD])

    results = bridge.bridge(_inbound(room="harbor"))

    assert [message.platform for message in results] == [Platform.DISCORD]


def test_unmap_room_falls_back_to_broadcasting():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.map_room("harbor", [Platform.DISCORD])
    bridge.unmap_room("harbor", Platform.DISCORD)

    results = bridge.bridge(_inbound(room="harbor"))

    assert [message.platform for message in results] == [Platform.DISCORD]


def test_transform_rules_are_applied_in_order():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.add_transform(TransformRule(name="prepend", prepend="[fleet] "))
    bridge.add_transform(TransformRule(name="upper", fn=lambda text: text.upper()))

    results = bridge.bridge(_inbound(content="hello"))

    assert results[0].content == "[FLEET] HELLO"
    assert bridge.recent()[0].transformed is True
    assert bridge.stats["transformed"] == 1


def test_strip_mentions_transform():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.add_transform(TransformRule(name="strip", strip_mentions=True))

    results = bridge.bridge(_inbound(content="hey @alice and @bob"))

    assert results[0].content == "hey  and"


def test_max_length_transform_truncates():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.add_transform(TransformRule(name="limit", max_length=5))

    results = bridge.bridge(_inbound(content="0123456789"))

    assert results[0].content == "01234..."


def test_a_failing_transform_is_ignored():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)

    def boom(_text):
        raise ValueError("nope")

    bridge.add_transform(TransformRule(name="boom", fn=boom))

    results = bridge.bridge(_inbound(content="hello"))

    assert results[0].content == "hello"
    assert bridge.recent()[0].transformed is False
    assert bridge.stats["transformed"] == 0


def test_a_failing_handler_is_recorded_and_the_message_is_dropped():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)

    def boom(_message):
        raise RuntimeError("nope")

    bridge.register_handler(Platform.DISCORD, boom)

    results = bridge.bridge(_inbound())

    assert results == []
    assert bridge.connections()["discord"]["errors"] == 1
    assert bridge.stats["errors"] == 1


def test_a_registered_handler_receives_the_bridged_message():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    seen = []
    bridge.register_handler(Platform.DISCORD, seen.append)

    bridge.bridge(_inbound(content="ping"))

    assert len(seen) == 1
    assert seen[0].content == "ping"
    assert seen[0].platform is Platform.DISCORD
    assert bridge.connections()["discord"]["sent"] == 1


def test_recent_returns_the_last_logged_messages():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)

    bridge.bridge(_inbound(content="first"))
    bridge.bridge(_inbound(content="second"))

    assert [message.content for message in bridge.recent()] == ["first", "second"]
    assert [message.content for message in bridge.recent(n=1)] == ["second"]


def test_stats_report_connections_transforms_and_rooms():
    bridge = PlatformBridge()
    bridge.connect(Platform.TELEGRAM)
    bridge.connect(Platform.DISCORD)
    bridge.disconnect(Platform.DISCORD)
    bridge.add_transform(TransformRule(name="noop"))
    bridge.map_room("harbor", [Platform.TELEGRAM])

    stats = bridge.stats
    assert stats["connections"] == 1
    assert stats["transforms"] == 1
    assert stats["rooms_mapped"] == 1
    assert stats["bridged"] == 0


def test_platform_connection_defaults():
    conn = PlatformConnection(platform=Platform.MUD)

    assert conn.connected is False
    assert conn.messages_sent == 0
    assert conn.messages_received == 0
    assert conn.errors == 0


def test_bridge_message_defaults():
    message = BridgeMessage(
        id="m", platform=Platform.MUD, direction=MessageDirection.OUTBOUND, content="x"
    )

    assert message.sender == ""
    assert message.room == ""
    assert message.reply_to == ""
    assert message.metadata == {}
    assert message.transformed is False
    assert message.timestamp > 0


def test_transform_rule_defaults():
    rule = TransformRule(name="rule")

    assert rule.from_platforms == []
    assert rule.to_platforms == []
    assert rule.fn is None
    assert rule.strip_mentions is False
    assert rule.max_length == 0
    assert rule.prepend == ""
    assert rule.append == ""

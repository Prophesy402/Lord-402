"""Races must not lose spots, sips or shuffles when things happen at the same time.

Each test uses a fake Discord channel that runs another player's action at the
moment the bot is waiting on Discord, which is when a stale save can do damage.
Run with: python -m pytest tests
"""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402

CH = 100
HOST = "1"


class FakeMessage:
    id = 555

    async def edit(self, **kw):
        pass

    async def pin(self, **kw):
        pass


class FakeChannel:
    """during(text) is awaited on every send, standing in for other players."""

    def __init__(self, cid=CH, during=None):
        self.id, self.sent, self.during = cid, [], during
        self.mention, self.parent = f"<#{cid}>", None

    async def send(self, content=None, **kw):
        self.sent.append(content)
        if self.during:
            await self.during(content)
        return FakeMessage()

    async def edit(self, **kw):
        pass


def message(uid, channel):
    async def reply(content, **kw):
        await channel.send(content)
    return SimpleNamespace(
        author=SimpleNamespace(id=int(uid), display_name=f"P{uid}", mention=f"<@{uid}>"),
        channel=channel, reply=reply)


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "DATA_PATH", tmp_path / "races.json")
    monkeypatch.setattr(bot, "_notify_sat_threshold", lambda *a: asyncio.sleep(0))
    monkeypatch.setattr(bot, "_run_spot_call_countdown", lambda *a: asyncio.sleep(0))
    real_sleep = asyncio.sleep
    monkeypatch.setattr(bot.asyncio, "sleep", lambda s: real_sleep(0))


def put_race(spots, size=10, **fields):
    race = bot.new_race("ER13", size, HOST)
    race["entries"] = [{"user_id": u, "name": f"P{u}", "spots": n, "at": ""} for u, n in spots]
    race.update(fields)
    bot.save_race(CH, race)


def sip(uid):
    race = bot.get_race(CH)
    bot._mark_confirmed(race, uid)
    bot.save_race(CH, race)


def once(action):
    done = []

    async def during(content):
        if not done:
            done.append(1)
            await action()
    return during


def test_spot_called_during_the_70_percent_reply_is_kept():
    put_race([("2", 6)])

    async def other_player():
        await bot.handle_spot_call(message("4", FakeChannel()), 1)

    asyncio.run(bot.handle_spot_call(message("3", FakeChannel(during=once(other_player))), 1))
    race = bot.get_race(CH)
    assert bot.entry_totals(race) == {"2": 6, "3": 1, "4": 1}
    assert race["sat_notified"]


def test_race_is_pending_before_the_full_reply_goes_out():
    put_race([("2", 9)])
    seen = []

    async def look():
        seen.append(bot.get_race(CH)["status"])

    asyncio.run(bot.handle_spot_call(message("3", FakeChannel(during=once(look))), 1))
    assert seen == ["pending"]


def test_two_race_commands_give_one_shuffle():
    put_race([("2", 5), ("3", 5)], status="pending", confirmed=["2", "3"])
    channel = FakeChannel()

    async def go():
        await asyncio.gather(bot.run_race_shuffle(channel, CH), bot.run_race_shuffle(channel, CH))

    asyncio.run(go())
    assert sum("PASTE THIS" in s for s in channel.sent) == 1
    # and it can't be shuffled again afterwards
    asyncio.run(bot.run_race_shuffle(channel, CH))
    assert sum("PASTE THIS" in s for s in channel.sent) == 1


def test_posted_order_matches_saved_order():
    put_race([("2", 5), ("3", 5)], status="pending", confirmed=["2", "3"])
    channel = FakeChannel()
    asyncio.run(bot.run_race_shuffle(channel, CH))
    order = bot.get_race(CH)["shuffled_order"]
    assert sorted(order) == sorted(bot.build_entry_list(bot.get_race(CH)))
    posted = next(s for s in channel.sent if "PASTE THIS" in s)
    assert "\n".join(f"{i}. {n}" for i, n in enumerate(order, 1)) in posted


def test_sip_during_the_shuffle_is_kept():
    put_race([("2", 5), ("3", 5)], status="pending", confirmed=["2"], vouched=["3"])

    async def late_sip():
        sip("3")

    asyncio.run(bot.run_race_shuffle(FakeChannel(during=once(late_sip)), CH))
    race = bot.get_race(CH)
    assert race["status"] == "shuffled"
    assert race["confirmed"] == ["2", "3"]


def test_reset_during_the_shuffle_stays_reset():
    put_race([("2", 10)], status="pending", confirmed=["2"])

    async def reset():
        bot.save_race(CH, None)

    channel = FakeChannel(during=once(reset))
    asyncio.run(bot.run_race_shuffle(channel, CH))
    assert bot.get_race(CH) is None
    assert not any("PASTE THIS" in s for s in channel.sent)


def test_failed_shuffle_can_be_run_again():
    put_race([("2", 10)], status="pending", confirmed=["2"])

    async def discord_down():
        raise RuntimeError("discord down")

    with pytest.raises(RuntimeError):
        asyncio.run(bot.run_race_shuffle(FakeChannel(during=once(discord_down)), CH))
    asyncio.run(bot.run_race_shuffle(FakeChannel(), CH))
    assert bot.get_race(CH)["status"] == "shuffled"


def test_sip_while_the_satellite_opens_is_kept():
    put_race([("2", 7)], sat_active=True, sat_notified=True)

    async def late_sip():
        sip("2")

    class Parent(FakeChannel):
        async def send(self, content=None, **kw):
            await super().send(content)

            async def create_thread(**kw):
                return FakeChannel(200)
            return SimpleNamespace(create_thread=create_thread)

    main = FakeChannel()
    main.parent = Parent(50, during=once(late_sip))
    asyncio.run(bot.open_sat_thread(
        main, bot.get_race(CH), SimpleNamespace(mention="<@1>", display_name="Host"),
        "SAT", 10, 100, image_file=None, image_url=None, notes=None))
    race = bot.get_race(CH)
    assert race["confirmed"] == ["2"]
    assert race["sat_thread_id"] == "200"


def test_sip_during_a_notes_edit_is_kept():
    put_race([("2", 10)], status="pending")

    async def late_sip(*a, **kw):
        sip("2")

    interaction = SimpleNamespace(
        channel_id=CH, channel=FakeChannel(), user=SimpleNamespace(display_name="Host"),
        response=SimpleNamespace(send_message=late_sip))
    asyncio.run(bot.update_race_notes(interaction, bot.get_race(CH), "new notes"))
    race = bot.get_race(CH)
    assert race["confirmed"] == ["2"]
    assert race["notes"] == "new notes"
    assert race["notes_message_id"] == "555"


def test_sat_results_that_fill_the_main_race_keep_sips(monkeypatch):
    put_race([("2", 9)], sat_active=True)
    sat = bot.new_race("SAT", 5, HOST)
    sat.update(sat_parent_id=str(CH), entries=[{"user_id": "3", "name": "P3", "spots": 5, "at": ""}])

    async def fetch(cid):
        sip("2")
        return FakeChannel()

    monkeypatch.setattr(bot.bot, "get_channel", lambda cid: None)
    monkeypatch.setattr(bot.bot, "fetch_channel", fetch)
    asyncio.run(bot._apply_sat_results(sat, 200, "1. P3"))
    race = bot.get_race(CH)
    assert race["status"] == "pending"
    assert bot.entry_totals(race) == {"2": 9, "3": 1}
    assert race["confirmed"] == ["2"]

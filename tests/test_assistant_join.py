"""Replay tests for looking at discussions, speaking in them, and the gates on what is said (JOIN, POL, GATE)."""

import json
import re
import sqlite3
from dataclasses import replace
from datetime import datetime

import pytest

from assistant_support import ALICE, BOB, BOT, CHAT, SITE, World
from briefing_skill.assistant import feedback, outbox, tasks
from briefing_skill.assistant.engine import Engine
from briefing_skill.assistant.constants import (
    ALERT_INPUT_FORMAT,
    BREAKER_LIMIT,
    CLUSTER_MAX_GAP_SECONDS,
    DEBOUNCE_SECONDS,
    REPORTS_PER_DAY,
    SESSION_SEARCHES,
    STALE_SECONDS,
    THREAD_MIN_INTERVAL_SECONDS,
)
from briefing_skill.assistant.policy import Policy
from briefing_skill.assistant.replies import compose_answer, within_limit
from briefing_skill.assistant.store import Store
from briefing_skill.assistant.timeutil import iso
from briefing_skill.assistant.topics import load_topics

KV = [(ALICE, "KV cache 卸载到内存的方案怎么做"), (BOB, "有没有人做过分层卸载"), (ALICE, "我记得有篇讲 CXL 内存池的")]
SMALL_TALK = [(ALICE, "午饭吃什么"), (BOB, "楼下那家面馆"), (ALICE, "走吧")]
OWNER = {"open_id": "ou_owner", "chat_id": "oc_dm"}
OTHER = "oc_" + "9" * 32
CONFIDENT = "KV cache 分层卸载怎么做"
LINK = re.compile(r"\]\((https?://\S+?)\)")


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def shown(world, task) -> set[str]:
    return {candidate["id"] for candidate in world.task_input(task)["candidates"]}


def queue(world, key, kind, reply_to, text, thread_key=None, chat_id=CHAT):
    with world.store.transaction() as connection:
        outbox.enqueue(
            world.store, connection, key=key, kind=kind, chat_id=chat_id, reply_to=reply_to, text=text,
            thread_key=thread_key, now=world.now,
        )


# ---- when a discussion is looked at ----


def test_join_01_a_discussion_is_looked_at_as_soon_as_it_opens_however_lively(world):
    world.policy(proactive="auto")
    world.new_topic()
    first = world.say("光交换机这周要定")
    world.advance(DEBOUNCE_SECONDS - 2)
    world.engine.sweep()
    assert world.tasks(kind="contribute") == []

    world.advance(2)
    world.engine.sweep()
    look = world.tasks(kind="contribute")[0]
    # The discussion keeps going while the session is still thinking.
    for text in ("关键是调度", "整负载调度好做", "尾延迟有数吗", "那把调度定下来"):
        world.say(text, sender=BOB, root=first["message_id"], advance=3)
    world.engine.sweep()

    assert [task["task_id"] for task in world.tasks(kind="contribute")] == [look["task_id"]]
    assert len(world.task_input(look)["messages"]) == 5, "Later messages were not folded into the open look"
    assert world.reasons("evaluating") == {"looking"}


def test_join_02_one_look_at_a_time_and_at_least_thirty_seconds_apart(world):
    look = world.look(KV)
    root = look["thread_key"].split(":", 1)[1]
    world.apply(look, world.contribution(look, act="none"))
    world.say("那 SSD 上放冷的这部分呢", root=root)

    world.advance(THREAD_MIN_INTERVAL_SECONDS - 2)
    world.engine.sweep()
    assert world.tasks(kind="contribute") == [], "A second look came too soon"

    world.advance(3)
    world.engine.sweep()
    assert len(world.tasks(kind="contribute")) == 1


def test_join_03_one_message_from_one_person_is_looked_at(world):
    task = world.look([(ALICE, "液冷这块现在怎么部署")])
    assert len(world.task_input(task)["messages"]) == 1


def test_join_12_a_discussion_under_a_card_carries_the_idea(world):
    world.store.execute(
        "INSERT INTO registry(message_id, idea_id, issue_date, pushed_at) VALUES('om_card', 'idea_c', '2026-10-01', '2026-10-06T10:00:00')"
    )
    payload = world.task_input(world.look([(ALICE, "这个 idea 我们组之前试过类似的")], root="om_card"))
    assert payload["anchored_idea"]["id"] == "idea:idea_c"
    assert payload["topics"] == []  # the small repository configures none


def test_join_03b_a_look_left_waiting_through_an_outage_is_dropped(world):
    """The process died before it could look; joining a day-old message on restart would be odd."""

    world.discuss(KV)
    world.advance(STALE_SECONDS + 1)
    world.engine.sweep()
    assert world.tasks(kind="contribute") == [] and world.reasons("ignored") == {"stale"}


def test_a_ledger_from_an_older_version_is_brought_up_to_date(world, tmp_path):
    old = tmp_path / "old.sqlite"
    connection = sqlite3.connect(old)
    connection.executescript(
        """
        CREATE TABLE threads (thread_key TEXT PRIMARY KEY, chat_id TEXT NOT NULL, root_message_id TEXT, anchor_idea_id TEXT,
            muted_at TEXT, last_activity_ms INTEGER, last_assessed_ms INTEGER, last_recommended_ms INTEGER, updated_at TEXT NOT NULL);
        CREATE TABLE decisions (id TEXT PRIMARY KEY, kind TEXT NOT NULL, thread_key TEXT, trigger_id TEXT, policy_version TEXT NOT NULL,
            mode TEXT NOT NULL, outcome TEXT NOT NULL, rules_json TEXT NOT NULL, doc_ids_json TEXT NOT NULL, draft TEXT, created_at TEXT NOT NULL);
        INSERT INTO threads VALUES('oc_x:om_old', 'oc_x', 'om_old', NULL, NULL, 1, NULL, NULL, '2026-11-01T10:00:00');
        INSERT INTO decisions VALUES('d1', 'assess', 'oc_x:om_old', NULL, 'v', 'auto', 'recommended', '[]', '[]', NULL, '2026-11-01T10:00:00');
        """
    )
    connection.close()

    store = Store(old)
    assert store.migrated == ["threads.thread_id", "threads.last_task_ms", "decisions.scores_json", "decisions.act"]
    assert store.fetchone("SELECT * FROM threads")["last_task_ms"] is None  # the old row is kept, not rebuilt
    assert store.fetchone("SELECT outcome, act FROM decisions") == {"outcome": "recommended", "act": None}
    assert Store(old).migrated == []


# ---- what it says ----


def test_join_04_observe_records_what_it_would_say_and_sends_nothing(world):
    task = world.look(KV, proactive="observe")
    assert world.apply(task, world.contribution(task))["outcome"] == "observe_would_say"
    world.flush()
    assert world.outbox_rows() == [] and world.transport.calls == 0
    decision = world.store.fetchone("SELECT * FROM decisions WHERE kind='contribute'")
    assert (decision["outcome"], decision["mode"], decision["act"]) == ("observe_would_say", "observe", "add")
    assert decision["draft"].startswith("日报库里有一条相关的：")


def test_join_05_it_joins_with_a_framing_and_cited_documents_typed_into_the_channel(world):
    said = world.speak(KV)
    assert (said["kind"], said["reply_to"], said["chat_id"]) == ("recommendation", "", CHAT)  # hung under nothing
    assert said["text"] == (
        "日报库里有一条相关的：\n• 📄 **KV cache 分层卸载到内存与 SSD**（2026-10-01）：把冷 KV 卸载到内存后吞吐提升。 "
        f"[查看详情]({SITE}#archive?date=2026-10-01&item=aaaaaaaaaaaaaaaaaaaaaaaa)"
    )
    assert within_limit(said["text"], "recommendation")
    assert world.store.fetchone("SELECT outcome, act FROM decisions WHERE kind='contribute'") == {"outcome": "said", "act": "add"}


def test_join_15_a_notice_nobody_wrote_does_not_open_a_discussion(world):
    """A renamed-group notice arrives from history as a message nobody typed; the next message is not joined to it."""

    world.new_topic()
    assert world.say("", sender="", bot=True, via="history", message_id="om_notice")["decision"] == "blocked"
    world.advance(60)
    world.discuss(KV)
    world.advance(DEBOUNCE_SECONDS + 1)
    world.engine.sweep()
    task = world.tasks(kind="contribute")[0]
    assert task["thread_key"] == f"{CHAT}:om_1"  # the discussion's first message, not the notice
    assert world.apply(task, world.contribution(task))["outcome"] == "said"
    world.flush()
    assert world.transport.sent[-1]["reply_to"] == ""  # typed into the channel; the notice is nobody's message to hang from


def test_join_22_a_discussion_in_the_channel_is_answered_in_the_channel_and_one_in_a_thread_in_that_thread(world):
    typed = world.speak(KV)
    assert (typed["reply_to"], typed["chat_id"]) == ("", CHAT)

    world.new_topic()
    root = world.say("主频道的第一条")
    said = world.speak(KV, root=root["message_id"])
    assert said["reply_to"] == root["message_id"]


def test_join_16_a_discussion_under_another_bots_message_is_replied_to_where_a_person_spoke(world):
    """The platform refuses to reply to some message types, so the reply goes to the last message a person wrote."""

    world.say("", sender="ou_otherbot", bot=True, message_id="om_otherbot")
    task = world.look(KV, root="om_otherbot")
    assert world.apply(task, world.contribution(task))["outcome"] == "said"
    world.flush()
    said = world.transport.sent[-1]
    assert (said["reply_to"], said["key"]) == ("om_3", f"recommendation:{CHAT}:om_otherbot:{int(world.now)}")


@pytest.mark.parametrize("text", ["[看]", "……", "👍", "[OK]"], ids=["an emoji", "punctuation", "a pictograph", "a bracketed token"])
def test_join_17_a_message_with_no_words_opens_no_discussion(world, text):
    """An emoji on its own is kept, but it neither opens a discussion nor names one: the next message is not joined to it."""

    assert world.say(text)["reason"] == "no_words"
    world.advance(DEBOUNCE_SECONDS + 1)
    world.engine.sweep()
    assert world.tasks(kind="contribute") == []
    assert world.reasons("ignored") == {"no_words"}

    task = world.look(KV)
    assert task["thread_key"] == f"{CHAT}:om_2"  # the discussion's first message, not the emoji
    assert [message["text"] for message in world.task_input(task)["messages"]] == [line for _, line in KV]
    assert world.apply(task, world.contribution(task))["outcome"] == "said"
    world.flush()
    assert world.transport.sent[-1]["reply_to"] == ""  # typed into the channel, so there is no message to hang from


@pytest.mark.parametrize("text", ["666", "好", "哈哈[捂脸]", "ok"], ids=["digits", "one character", "words with an emoji", "letters"])
def test_join_18_words_still_open_a_discussion_whatever_comes_with_them(world, text):
    task = world.look([(ALICE, text)])
    assert task["thread_key"] == f"{CHAT}:om_1"


def test_join_19_an_emoji_that_addresses_the_assistant_is_still_answered(world):
    assert world.say("[看]", mention=True)["decision"] == "refine"


def test_join_20_nearby_context_is_dated_and_comes_from_the_last_day_only(world):
    def said_earlier(message_id: str, text: str, age_seconds: float) -> None:
        world.store.execute(
            "INSERT INTO events(trigger_id, message_id, chat_id, thread_key, sender_id, is_bot, is_mention, is_direct, is_reply, "
            "created_ms, text, text_hash, first_via, received_at) VALUES(?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?, 'event', ?)",
            (f"feishu:{message_id}", message_id, CHAT, f"{CHAT}:{message_id}", ALICE, int((world.now - age_seconds) * 1000), text, text, iso(world.now)),
        )

    moment = world.now
    said_earlier("om_old", "三周前的一个问题", 3 * 24 * 3600)
    said_earlier("om_recent", "不久前聊的另一个话题", 600)
    task = world.look(KV)
    assert [(message["text"], message["at"]) for message in world.task_input(task)["nearby"]] == [
        ("不久前聊的另一个话题", iso(int((moment - 600) * 1000) / 1000))
    ]


def test_join_21_a_wordless_reply_extends_no_look(world):
    world.discuss(KV)
    wordless = world.say("……", root="om_1")
    assert (wordless["decision"], wordless["reason"]) == ("ignored", "no_words")
    assert world.store.fetchone("SELECT thread_key FROM events WHERE message_id='om_4'")["thread_key"] == f"{CHAT}:om_1"


def test_join_06_a_proposal_gets_a_structured_review(world):
    task = world.look([(ALICE, "我有个想法：把冷的 KV 放到内存里，热数据留在显存")])
    assert world.apply(task, world.contribution(task, act="review", framing="这个思路和日报库对得上："))["outcome"] == "said"
    world.flush()
    lines = world.sent()[-1].split("\n")
    assert lines[0] == "这个思路和日报库对得上："
    assert lines[1].startswith("支持它的证据：📄 **KV cache 分层卸载到内存与 SSD**（2026-10-01）：")
    assert lines[-1] == "库里还没找到的：库里没有对应内容"


def test_join_07_nothing_to_add_is_recorded_as_silence(world):
    task = world.look(SMALL_TALK)
    assert world.apply(task, world.contribution(task, act="none")) == {"ok": True, "outcome": "silent", "act": "none"}
    world.flush()
    assert world.outbox_rows() == [] and world.reasons("silent") == {"none:silent"}


def test_join_10_a_look_that_never_ran_ends_in_silence(world):
    task = world.look(KV)
    world.advance(901)
    world.engine.sweep()
    world.flush()
    assert world.store.fetchone("SELECT status FROM tasks WHERE task_id=?", (task["task_id"],))["status"] == "expired"
    assert world.reasons("silent") == {"contribute_expired"} and world.outbox_rows() == []


# ---- what the session writes is checked ----


def test_join_13_only_what_the_session_was_shown_may_be_cited_however_it_searched(world):
    task = world.look(KV)
    hidden = next(doc["id"] for doc in world.index.docs if doc["id"] not in shown(world, task))
    result = world.apply(task, world.contribution(task, doc_id=hidden))
    assert result["ok"] is False and any("was not shown" in error for error in result["errors"])

    task = world.look([(BOB, "那存储介质的发展呢")], root="")
    assert tasks.log_search(world.store, task["task_id"], "存储介质 HBF", [hidden], world.now)
    assert world.apply(task, world.contribution(task, doc_id=hidden))["outcome"] == "said"


def test_a_session_may_search_only_a_few_times_and_only_its_own_open_task(world):
    task = world.look(KV)
    for _ in range(SESSION_SEARCHES):
        assert tasks.log_search(world.store, task["task_id"], "查询", [], world.now)
    assert not tasks.log_search(world.store, task["task_id"], "再一次", [], world.now)
    assert tasks.searchable(world.store, "no-such-task") is None
    world.apply(task, world.contribution(task, act="none"))
    assert tasks.searchable(world.store, task["task_id"]) is None


def test_join_14_the_framing_must_answer_the_discussion_and_use_only_given_numbers(world):
    task = world.look(KV)
    quote = world.task_input(task)["messages"][0]["text"][:6]
    far = world.contribution(task, quote="这句原话并不在讨论里")
    assert world.apply(task, far)["errors"] == [
        "quote is not verbatim from the discussion: '这句原话并不在讨论里'",
        "quote is not verbatim: '这句原话并不在讨论里'",
    ]

    task = world.look([(ALICE, "首包延迟能降到 1.5 秒吗")])
    invented = world.contribution(task, framing="日报里有工作把它降到了 1.2 秒：")
    assert world.apply(task, invented)["errors"] == [
        "a number in the framing appears in no cited document nor in the discussion: 1.2"
    ]
    task = world.look([(ALICE, "首包延迟能降到 1.5 秒吗")])
    echoed = world.contribution(task, framing="你们说的 1.5 秒，日报里有一条相关的：")
    assert world.apply(task, echoed)["outcome"] == "said"


def test_it_does_not_repeat_what_it_already_said_in_a_discussion(world):
    first = world.look(KV)
    cited = world.task_input(first)["candidates"][0]["id"]
    world.apply(first, world.contribution(task=first, doc_id=cited))
    world.advance(THREAD_MIN_INTERVAL_SECONDS + 1)
    second = world.look([(BOB, "还有别的吗")], root=first["thread_key"].split(":", 1)[1])
    assert world.task_input(second)["already_said"][0]["id"] == cited
    result = world.apply(second, world.contribution(task=second, doc_id=cited))
    assert result["ok"] is False and any("already said" in error for error in result["errors"])


def test_invalid_output_is_final_and_ends_in_silence(world):
    task = world.look(KV)
    assert world.apply(task, {"schema_version": 1, "_task": {"task_id": task["task_id"], "kind": "contribute"}, "act": "add"})["ok"] is False
    assert world.store.fetchone("SELECT status FROM tasks WHERE task_id=?", (task["task_id"],))["status"] == "invalid"
    assert world.outbox_rows() == []


# ---- the owner ----


def test_join_08_a_coverage_gap_is_reported_to_the_owner_in_private_with_real_names(world):
    world.store.set_meta("report_to", OWNER)
    world.store.set_meta("member_names", {ALICE: "张三", BOB: "李四"})
    task = world.look([(ALICE, "我们在评估后端网络迁到超以太"), (BOB, "拥塞控制成熟吗")])
    assert world.apply(task, world.contribution(task, act="gap"))["outcome"] == "reported"
    world.flush()
    assert [row["kind"] for row in world.outbox_rows()] == ["report"]
    sent = world.transport.sent[-1]
    assert (sent["chat_id"], sent["reply_to"]) == ("oc_dm", "")
    opening = sent["text"].split("\n")[0]
    assert opening.startswith("群里在讨论一个日报没覆盖的方向（") and opening.endswith("，2 条消息，张三、李四）")
    assert "建议加的检索词：新检索词" in sent["text"] and "python briefing.py assistant report show gap-" in sent["text"]
    report = world.store.fetchone("SELECT * FROM reports")
    assert (report["kind"], report["status"]) == ("gap", "sent")
    assert world.reasons("reported") == {"gap:reported"}


def test_gap_reports_wait_for_an_owner_and_keep_within_a_daily_budget(world):
    def report(lines):
        task = world.look(lines)
        assert world.apply(task, world.contribution(task, act="gap"))["outcome"] == "reported"

    report([(ALICE, "我们在评估一个新方向")])
    assert world.store.fetchone("SELECT status FROM reports")["status"] == "recorded"  # nobody to tell yet
    assert world.outbox_rows() == []

    world.store.set_meta("report_to", OWNER)
    for index in range(REPORTS_PER_DAY):
        report([(ALICE, f"又一个没人覆盖的方向 {index}")])
    report([(ALICE, "第五个方向")])
    statuses = [row["status"] for row in world.store.fetchall("SELECT status FROM reports ORDER BY created_at")]
    assert statuses == ["recorded"] + ["queued"] * REPORTS_PER_DAY + ["recorded"]
    assert len(world.outbox_rows()) == REPORTS_PER_DAY


# ---- what stops it from speaking ----


def test_join_09_a_dislike_silences_that_thread_and_mute_or_off_silence_everything(world):
    said = world.speak([(ALICE, "KV cache 卸载怎么做"), (BOB, "有没有人做过分层卸载"), (ALICE, "CXL 内存池呢")])
    assert said["reply_to"] == ""  # typed into the channel, so the next message simply joins the same discussion
    assert world.engine.on_reaction({"message_id": f"sent_{said['key']}", "emoji": "ThumbsDown", "operator_id": ALICE})["recorded"]
    world.advance(THREAD_MIN_INTERVAL_SECONDS + 1)
    world.discuss([(BOB, "再来一句")])
    world.advance(DEBOUNCE_SECONDS + 1)
    world.engine.sweep()
    assert world.reasons("ignored") == {"thread_muted"}

    policy = Policy.load(world.store)
    policy.muted_until = world.now + 600
    policy.save(world.store)
    world.new_topic()
    world.discuss([(ALICE, "静音期间的一句话")])
    world.advance(DEBOUNCE_SECONDS + 1)
    world.engine.sweep()
    assert world.reasons("ignored") == {"thread_muted", "muted"}

    world.policy(proactive="off")
    world.new_topic()
    assert world.say("关闭期间的一句话")["reason"] == "proactive_off"  # not even looked at
    assert world.tasks(kind="contribute") == []


def test_join_11_the_breaker_pauses_speaking_and_tells_the_owner(world):
    world.store.set_meta("report_to", OWNER)
    with world.store.transaction() as connection:
        for index in range(BREAKER_LIMIT):
            connection.execute(
                "INSERT INTO outbox(id, kind, chat_id, reply_to, thread_key, text, status, attempts, created_at, sent_at) VALUES(?, 'recommendation', ?, ?, ?, 'x', 'sent', 1, ?, ?)",
                (f"past-{index}", CHAT, f"om_old_{index}", f"{CHAT}:om_old_{index}", iso(world.now - 60), iso(world.now - 60)),
            )
    world.discuss(KV)
    world.advance(DEBOUNCE_SECONDS + 1)
    world.engine.sweep()
    assert world.tasks(kind="contribute") == [] and world.reasons("ignored") == {"breaker"}
    notice = world.store.fetchone("SELECT * FROM reports WHERE kind='notice'")
    assert notice["status"] == "queued" and json.loads(notice["body_json"])["text"].startswith("主动发言一小时超过了")
    assert world.say(CONFIDENT, mention=True)["decision"] == "answered"  # a mention is still answered


def test_below_the_breaker_nothing_is_paused(world):
    with world.store.transaction() as connection:
        for index in range(BREAKER_LIMIT - 1):
            connection.execute(
                "INSERT INTO outbox(id, kind, chat_id, reply_to, thread_key, text, status, attempts, created_at, sent_at) VALUES(?, 'recommendation', ?, ?, ?, 'x', 'sent', 1, ?, ?)",
                (f"past-{index}", CHAT, f"om_old_{index}", f"{CHAT}:om_old_{index}", iso(world.now - 60), iso(world.now - 60)),
            )
    assert world.look(KV)["kind"] == "contribute"


# ---- a new issue ----


def test_an_alert_offers_the_new_issue_beside_the_groups_discussions(world):
    world.discuss([(ALICE, "KV cache 卸载之后吞吐怎么样")])
    world.advance(DEBOUNCE_SECONDS + 1)
    world.engine.sweep()
    look = world.tasks(kind="contribute")[0]
    world.apply(look, world.contribution(look, act="none"))
    assert world.engine.queue_alert("2026-10-01", world.now) and not world.engine.queue_alert("2026-10-01", world.now)

    task = world.tasks(kind="alert")[0]
    payload = world.task_input(task)
    assert {item["id"] for item in payload["items"]} == {"item:" + "a" * 24, "item:" + "b" * 24}
    assert [message["text"] for message in payload["discussions"]] == ["KV cache 卸载之后吞吐怎么样"]
    outside = {"schema_version": 1, "_task": {"task_id": task["task_id"], "kind": "alert"},
               "picks": [{"doc_id": "radar:radar-1", "quote": "KV cache", "why": "不在这期里"}]}
    assert world.apply(task, outside)["errors"] == ["doc_id is not from this issue: radar:radar-1"]


def test_an_alert_is_one_message_with_what_the_session_picked(world):
    look = world.look([(ALICE, "KV cache 卸载之后吞吐怎么样")])
    world.apply(look, world.contribution(look, act="none"))
    world.engine.queue_alert("2026-10-01", world.now)
    task = world.tasks(kind="alert")[0]
    pick = {"doc_id": "item:" + "a" * 24, "quote": "KV cache 卸载", "why": "命中之后吞吐能提升，和你们问的对得上。"}
    assert world.apply(task, {"schema_version": 1, "_task": {"task_id": task["task_id"], "kind": "alert"}, "picks": [pick]})["outcome"] == "said"
    world.flush()
    sent = world.transport.sent[-1]
    assert (sent["kind"], sent["reply_to"], sent["chat_id"]) == ("alert", "", CHAT)
    lines = sent["text"].split("\n")
    assert lines[0] == "新一期日报（2026-10-01）里有 1 条和你们最近的讨论相关："
    assert lines[1] == "• 命中之后吞吐能提升，和你们问的对得上。"
    assert lines[2].startswith("  📄 **KV cache 分层卸载到内存与 SSD**（2026-10-01）：") and within_limit(sent["text"], "alert")


def test_nothing_relevant_in_a_new_issue_means_no_message(world):
    look = world.look([(ALICE, "午饭吃什么")])
    world.apply(look, world.contribution(look, act="none"))
    world.engine.queue_alert("2026-10-01", world.now)
    task = world.tasks(kind="alert")[0]
    quiet = {"schema_version": 1, "_task": {"task_id": task["task_id"], "kind": "alert"}, "picks": []}
    assert world.apply(task, quiet) == {"ok": True, "outcome": "silent", "picks": 0} and world.outbox_rows() == []


def test_an_alert_is_offered_even_when_the_group_has_discussed_nothing(world):
    """A quiet group is offered the issue along its directions and the ideas new in it: every issue is offered."""

    assert world.engine.queue_alert("2026-10-01", world.now) is True
    payload = world.task_input(world.tasks(kind="alert")[0])
    assert payload["format"] == ALERT_INPUT_FORMAT and payload["discussions"] == []
    assert payload["covered_topics"] == [] and payload["already_told"] == [] and payload["directions"] == []
    assert [idea["id"] for idea in payload["ideas"]] == ["idea:idea_c"] and payload["ideas"][0]["plain"] is None
    assert (payload["items"][0]["topic"], payload["items"][0]["topic_name"]) == ("tpn", "tpn")  # no configured name: the id stands
    assert world.engine.queue_alert("2026-10-01", world.now) is False  # once an issue


def test_an_alert_ties_a_pick_only_to_what_was_said_since_the_previous_alert(world):
    """Nobody spoke between two issues: the second one is not tied to the old question again."""

    world.discuss([(ALICE, "KV cache 卸载之后吞吐怎么样")])
    world.engine.queue_alert("2026-10-01", world.now)
    first = world.tasks(kind="alert")[0]
    assert [message["text"] for message in world.task_input(first)["discussions"]] == ["KV cache 卸载之后吞吐怎么样"]

    world.publish("2026-10-20")
    world.engine.queue_alert("2026-10-20", world.now)
    second = world.tasks(kind="alert")[1]
    assert world.task_input(second)["discussions"] == []
    task = {"task_id": second["task_id"], "kind": "alert"}
    stale = {"schema_version": 1, "_task": task, "picks": [{"doc_id": "item:" + "c" * 24, "quote": "KV cache 卸载", "why": "又是对着旧问题。"}]}
    assert world.apply(second, stale)["errors"] == ["quote is not verbatim: 'KV cache 卸载'"]

    world.advance(60)
    world.discuss([(BOB, "那 SSD 上放冷的这部分呢")])
    world.publish("2026-10-27")
    world.engine.queue_alert("2026-10-27", world.now)
    third = world.tasks(kind="alert")[1]  # the second one was refused and is no longer waiting
    assert [message["text"] for message in world.task_input(third)["discussions"]] == ["那 SSD 上放冷的这部分呢"]


def test_a_pick_by_direction_is_labelled_with_its_topic_and_an_idea_asks_for_a_verdict(world):
    world.engine.queue_alert("2026-10-01", world.now)
    task = world.tasks(kind="alert")[0]
    pick = {"doc_id": "idea:idea_c", "source": "direction", "topic": "storage", "why": "这个想法说 HBF 也许能替代 SSD，请大家看看靠不靠谱。"}
    assert world.apply(task, {"schema_version": 1, "_task": {"task_id": task["task_id"], "kind": "alert"}, "picks": [pick]})["outcome"] == "said"
    world.flush()
    lines = world.transport.sent[-1]["text"].split("\n")
    assert lines[0] == "新一期日报（2026-10-01）里，你们关注的方向上有 1 条值得看："
    assert lines[1] == "• 【storage】这个想法说 HBF 也许能替代 SSD，请大家看看靠不靠谱。"
    assert lines[2].startswith("  💡 **HBF 能否替代 SSD**") and lines[-1] == "觉得有用点 👍，不相关点 👎"


def test_a_mixed_alert_names_the_topic_of_a_direction_pick_only(world):
    world.discuss([(ALICE, "KV cache 卸载之后吞吐怎么样")])
    world.engine.queue_alert("2026-10-01", world.now)
    task = world.tasks(kind="alert")[0]
    tied = {"doc_id": "item:" + "a" * 24, "quote": "KV cache 卸载", "why": "命中之后吞吐能提升。"}
    along = {"doc_id": "item:" + "b" * 24, "source": "direction", "topic": "tpn", "why": "按整负载调度光交换机能降低尾延迟。"}
    output = {"schema_version": 1, "_task": {"task_id": task["task_id"], "kind": "alert"}, "picks": [tied, along]}
    assert world.apply(task, output)["outcome"] == "said"
    world.flush()
    lines = world.transport.sent[-1]["text"].split("\n")
    assert lines[0] == "新一期日报（2026-10-01）里有 2 条值得看："
    assert lines[1] == "• 命中之后吞吐能提升。" and lines[3] == "• 【tpn】按整负载调度光交换机能降低尾延迟。"
    assert lines[-1].startswith("  📄 **")  # no idea in it, so no call for a verdict
    assert world.store.fetchone("SELECT doc_ids_json FROM decisions WHERE kind='alert'")["doc_ids_json"] == json.dumps(
        ["item:" + "a" * 24, "item:" + "b" * 24]
    )


def test_the_door_refuses_what_would_repeat_an_old_topic(world):
    """Told before, a second pick on one topic, a topic the previous alert covered: each is refused."""

    payload = {
        "items": [{"id": "item:" + "a" * 24}, {"id": "item:" + "b" * 24}], "judgements": [], "ideas": [{"id": "idea:idea_c"}], "discussions": [],
        "covered_topics": [{"topic": "storage", "alert": "2026-10-01"}],
        "already_told": [{"id": "item:" + "b" * 24, "title": "", "topic": "tpn", "alert": "2026-10-01"}],
    }

    def pick(suffix: str, topic: str) -> dict[str, str]:
        return {"doc_id": "item:" + suffix * 24, "source": "direction", "topic": topic, "why": "这条讲的是新做法。"}

    repeats = {"picks": [pick("a", "tpn"), pick("b", "tpn"), {"doc_id": "idea:idea_c", "source": "direction", "topic": "storage", "why": "请大家看看。"}]}
    assert world.engine._alert_errors(repeats, payload) == [
        "already told to the group: item:" + "b" * 24,
        "topic already used by another pick: tpn",
        "topic was covered by a recent alert: storage",
    ]
    wrong_topic = {"picks": [pick("a", "storage")]}
    assert world.engine._alert_errors(wrong_topic, payload) == ["topic is not the document's own: 'storage'"]
    with_number = {"picks": [{"doc_id": "item:" + "a" * 24, "source": "direction", "topic": "tpn", "why": "吞吐提升了 3 倍。"}]}
    assert world.engine._alert_errors(with_number, payload) == ["a number in the pick appears in no cited document: 3"]


def test_the_topics_of_the_last_two_alerts_are_left_alone():
    """One subject spreads over several topics and one alert rarely covers all of them."""
    told = [
        {"id": "d1", "topic": "tpn", "alert": "2026-10-27"},
        {"id": "d2", "topic": "kv", "alert": "2026-10-27"},
        {"id": "d3", "topic": "tpn", "alert": "2026-10-20"},
        {"id": "d4", "topic": "storage", "alert": "2026-10-20"},
        {"id": "d5", "topic": "dpu", "alert": "2026-10-13"},
    ]
    assert Engine._covered_topics(told) == [
        {"topic": "tpn", "alert": "2026-10-27"},
        {"topic": "kv", "alert": "2026-10-27"},
        {"topic": "storage", "alert": "2026-10-20"},
    ]


def test_every_configured_topic_is_read_whether_a_file_lists_topics_or_holds_one(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "topics.yaml").write_text(
        "topics:\n  - id: tpn\n    name: 状态感知网络\n    directions:\n      - id: kv\n        name: KV 传输\n", encoding="utf-8"
    )
    (tmp_path / "config" / "topics-frontier.yaml").write_text(
        "topic:\n  id: frontier_exploration\n  name: 边界探索\n  directions:\n  - id: systems\n    name: 系统机制迁移\n", encoding="utf-8"
    )
    topics = load_topics(tmp_path)
    assert [(topic["id"], topic["name"]) for topic in topics] == [("frontier_exploration", "边界探索"), ("tpn", "状态感知网络")]
    assert [direction["id"] for direction in topics[0]["directions"]] == ["systems"]


def test_an_alert_is_matched_against_its_own_groups_discussions_only(world):
    """The alert goes to the first group; what was said in another group is not shown to the session."""

    world.engine = Engine(
        world.store, world.index, replace(world.config, chat_whitelist=(CHAT, OTHER)), world.root, world.state,
        bot_ids=(BOT,), clock=lambda: world.now,
    )
    world.discuss([(ALICE, "KV cache 卸载之后吞吐怎么样")])
    world.say("另一群里在聊午饭吃什么", chat=OTHER)
    assert world.engine.queue_alert("2026-10-01", world.now)
    payload = world.task_input(world.tasks(kind="alert")[0])
    assert [message["text"] for message in payload["discussions"]] == ["KV cache 卸载之后吞吐怎么样"]


# ---- policy ----


def test_pol_01_the_version_follows_the_two_switches_and_every_decision_carries_it(world):
    default = Policy.load(world.store)
    assert (default.explicit, default.proactive) == (True, "auto")
    quiet = world.policy(explicit=False)
    assert len({default.version, quiet.version, world.policy(proactive="off").version}) == 3

    world.policy(explicit=False)
    task = world.look(KV)
    world.apply(task, world.contribution(task))
    assert {row["policy_version"] for row in world.store.fetchall("SELECT policy_version FROM decisions WHERE kind='contribute'")} == {quiet.version}


def test_pol_02_a_change_of_mode_voids_looks_in_flight_but_not_card_copy(world):
    look = world.look(KV)
    world.say("光交换机和 KV 卸载哪个更急", mention=True)
    feedback.prepare(world.root, world.config, world.state, world.store, "2026-10-20", world.now)
    world.policy(proactive="off")
    world.engine.sweep()
    statuses = {row["kind"]: row["status"] for row in world.store.fetchall("SELECT * FROM tasks")}
    assert statuses == {"contribute": "invalid", "refine": "invalid", "card_copy": "pending"}
    assert world.reasons("silent") == {"contribute_policy_changed"}


def test_pol_03_a_command_written_in_a_group_message_changes_nothing(world):
    before = Policy.load(world.store)
    world.say("assistant mode proactive off")
    world.say("assistant mute 1h", mention=True)
    world.flush()
    after = Policy.load(world.store)
    assert (after.version, after.muted_until) == (before.version, 0.0)


# ---- the gates on what leaves ----


def test_gate_01_a_reply_nobody_asked_for_is_refused_at_the_door(world):
    world.say("一个人发的普通消息")
    world.say(CONFIDENT, mention=True, sender="ou_other_bot", bot=True)
    queue(world, "answer:unaddressed", "answer", "om_1", "没人问的回答")
    queue(world, "answer:bot", "answer", "om_2", "回答机器人的")
    queue(world, f"answer:feishu:om_1", "answer", "", "直接发在群里、但没人问过的回答")
    queue(world, "recommendation:unverified", "recommendation", "om_1", "没有决策的接话", thread_key=f"{CHAT}:om_1")
    queue(world, "report:orphan", "report", "", "没有记录的报告", chat_id="oc_dm")

    assert world.flush() == {"sent": 0, "retry": 0, "gone": 0, "failed": 0, "refused": 5}
    assert world.transport.calls == 0
    reasons = {row["id"]: row["last_error"] for row in world.outbox_rows()}
    assert reasons["answer:unaddressed"] == "The message being answered did not come from a person addressing the assistant"
    assert reasons[f"answer:feishu:om_1"] == "The message being answered did not come from a person addressing the assistant"
    assert reasons["recommendation:unverified"] == "No accepted decision to speak covers this message"
    assert reasons["report:orphan"] == "No queued report covers this message"


def test_gate_01_a_contribution_is_held_once_the_mode_leaves_auto(world):
    task = world.look(KV)
    world.apply(task, world.contribution(task))
    world.policy(proactive="off")
    assert world.flush()["refused"] == 1
    assert world.transport.calls == 0 and world.outbox_rows()[0]["last_error"] == "Proactive mode is no longer auto"


def test_gate_02_a_long_reply_is_shortened_first_and_refused_when_it_cannot_fit(world):
    long_doc = {**world.index.get("item:" + "a" * 24), "lead": "这是一句很长的结论。" * 40}
    answer = compose_answer([{"doc": long_doc}], refined=True)
    assert within_limit(answer, "answer") and "[查看详情](" in answer
    assert answer.count("这是一句很长的结论") < 40  # the lead was cut at a sentence end

    queue(world, "answer:long", "answer", "om_1", "词" * 701)
    row = world.outbox_rows()[-1]
    assert (row["status"], row["last_error"]) == ("refused", "Exceeds the answer length limit: 701 characters")
    assert world.flush()["sent"] == 0 and world.transport.calls == 0


@pytest.mark.parametrize("field", ["framing", "quote"])
def test_gate_03_a_link_outside_the_index_is_rejected(world, field):
    task = world.look(KV)
    output = world.contribution(task)
    output[field] = "详见 https://arxiv.org/abs/2401.00001"
    result = world.apply(task, output)
    assert result["ok"] is False
    assert result["errors"][0] == "Output contains a link outside the index: https://arxiv.org/abs/2401.00001"
    assert world.outbox_rows() == []


def test_gate_04_and_05_a_mixed_day_leaves_only_answers_and_contributions_with_index_links_and_no_identity(world):
    world.say(CONFIDENT, mention=True)
    world.speak(KV)
    silent = world.look(SMALL_TALK)
    world.apply(silent, world.contribution(silent, act="none"))
    rows = world.outbox_rows()
    assert {row["kind"] for row in rows} == {"answer", "recommendation"} == set(outbox.ALLOWED_KINDS) - {"card", "alert", "report"}
    links = {url for row in rows for url in LINK.findall(row["text"])}
    assert links and links <= {doc["url"] for doc in world.index.docs}
    assert all(within_limit(row["text"], row["kind"]) for row in rows)
    with pytest.raises(outbox.OutboxError, match="not allowed"):
        queue(world, "progress", "progress", "om_1", "正在处理")
    for text in world.sent():
        assert re.search(r"[\u3400-\u9fff]", text)
        assert not re.search("我是|作为|助手|机器人|assistant|AI", text)

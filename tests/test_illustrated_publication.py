from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from bs4 import BeautifulSoup
from jsonschema import Draft202012Validator

from briefing_skill import demo as demo_module
from briefing_skill import emailer as emailer_module
from briefing_skill import pipeline as pipeline_module
from briefing_skill.db import Database
from briefing_skill.illustrated_publication import (
    IAN_STYLE_SKILL,
    TASK_TYPE,
    _host_execution_policy,
    _ian_persona_contract,
    _illustration_input,
    _same_illustration_input,
    install_illustrated_publication,
    render_illustrated_html,
)
from briefing_skill.tasks import TASK_BINDING_KEY, TaskService
from briefing_skill.utils import now_iso, read_json, stable_hash, write_json


def _base_email() -> str:
    return """<!doctype html><html><body><table>
<tr id="judgement-row"><td><table data-reader-role="judgement"><tr><td>本期判断</td></tr></table></td></tr>
<tr id="tpn-row"><td><a id="topic-tpn"></a>TPN</td></tr>
<tr data-reader-row="deep-row" id="deep-1"><td>deep-1</td></tr>
<tr data-reader-row="deep-row" id="deep-2"><td>deep-2</td></tr>
<tr id="agent-row"><td><a id="topic-agent_acceleration"></a>Agent</td></tr>
<tr data-reader-row="deep-row" id="deep-3"><td>deep-3</td></tr>
<tr data-reader-row="deep-row" id="deep-4"><td>deep-4</td></tr>
</table></body></html>"""


def _published_url(index: int) -> str:
    return (
        "https://raw.githubusercontent.com/QiliangLi/technical-briefing-skill/"
        + "a" * 40
        + f"/published-assets/demo/image-{index}.png"
    )


def _generated(
    index: int,
    path: Path,
    *,
    topic_id: str = "tpn",
    bound_item_ids: list[str] | None = None,
    persona_used: bool = True,
) -> dict:
    return {
        "concept_name": f"解释图{index}",
        "status": "generated",
        "placement": "after_topic_header",
        "topic_id": topic_id,
        "bound_item_ids": bound_item_ids or [f"item-{index}"],
        "generated_asset_path": str(path),
        "published_asset_url": _published_url(index),
        "alt": f"解释图{index}",
        "caption": f"综合本专题关键条目（条目{index}）的机制。",
        "persona_used": persona_used,
        "qa_notes": [],
    }


def _write_ian_persona_fixture(root: Path) -> dict[str, str]:
    persona_dir = root / "assets" / "persona" / "ian-qiliang"
    persona_dir.mkdir(parents=True, exist_ok=True)
    (persona_dir / "overlay.md").write_text("# Qiliang overlay\n", encoding="utf-8")

    references = {
        "identity_anchor": "pics/圆框形象/identity.png",
        "action_anchor": "pics/方框形象/action.png",
        "wide_scene_anchor": "pics/圆框形象/wide.png",
    }
    for relative in references.values():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")

    (persona_dir / "reference-manifest.yaml").write_text(
        "\n".join(
            [
                "version: 1",
                f"base_skill: {IAN_STYLE_SKILL}",
                "identity_anchor:",
                f"  path: {references['identity_anchor']}",
                "action_anchor:",
                f"  path: {references['action_anchor']}",
                "wide_scene_anchor:",
                f"  path: {references['wide_scene_anchor']}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return references


def _two_topic_manifest(first: Path, second: Path, placement: str) -> dict:
    return {
        "status": "complete",
        "illustrations": [
            {
                "concept_name": "Agent检索路径",
                "status": "generated",
                "placement": placement,
                "topic_id": "agent_acceleration",
                "bound_item_ids": ["item-agent-1"],
                "generated_asset_path": str(second),
                "published_asset_url": _published_url(2),
                "alt": "Agent检索路径图",
                "caption": "综合条目Agent检索路径的机制。",
                "persona_used": True,
                "qa_notes": [],
            },
            {
                "concept_name": "跨节点取数决策",
                "status": "generated",
                "placement": placement,
                "topic_id": "tpn",
                "bound_item_ids": ["item-tpn-1", "item-tpn-2"],
                "generated_asset_path": str(first),
                "published_asset_url": _published_url(1),
                "alt": "跨节点取数决策图",
                "caption": "综合条目跨节点取数的机制。",
                "persona_used": True,
                "qa_notes": [],
            },
            {
                "concept_name": "失败图不进入邮件",
                "status": "failed",
                "placement": placement,
                "topic_id": "tpn",
                "bound_item_ids": ["item-tpn-1"],
                "generated_asset_path": None,
                "published_asset_url": None,
                "alt": "",
                "caption": "",
                "persona_used": False,
                "qa_notes": ["failed"],
            },
        ],
        "notes": [],
    }


@pytest.mark.parametrize("placement", ["after_topic_header", "before_topic"])
def test_topic_illustrations_render_directly_below_their_topic_headers(tmp_path: Path, placement: str) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    first.write_text("fixture", encoding="utf-8")
    second.write_text("fixture", encoding="utf-8")
    base = _base_email()
    # ``before_topic`` is the retired vocabulary: a stored manifest must still
    # render in the current layout because Python owns the placement.
    rendered = render_illustrated_html(tmp_path, base, _two_topic_manifest(first, second, placement))
    soup = BeautifulSoup(rendered, "html.parser")
    illustrations = soup.select('tr[data-reader-role="explanatory-illustration"]')

    assert len(illustrations) == 2
    assert all(node["data-persona-used"] == "1" for node in illustrations)
    for node in illustrations:
        topic_row = node.find_previous_sibling("tr")
        assert topic_row is not None
        anchor = topic_row.find("a", id=lambda value: bool(value and value.startswith("topic-")))
        assert anchor is not None
        topic_id = anchor["id"].removeprefix("topic-")
        assert node["data-illustration-slot"] == f"after_topic_header:{topic_id}"
        next_row = node.find_next_sibling("tr")
        assert next_row is not None and next_row.get("data-reader-role") != "explanatory-illustration"
    agent_header = rendered.index('id="topic-agent_acceleration"')
    assert agent_header < rendered.index("Agent检索路径") < rendered.index('id="deep-3"')
    tpn_header = rendered.index('id="topic-tpn"')
    assert tpn_header < rendered.index("跨节点取数决策") < rendered.index('id="deep-1"')


def test_illustration_frame_marks_the_topic_figure_without_touching_cards(tmp_path: Path) -> None:
    image = tmp_path / "tpn.png"
    image.write_text("fixture", encoding="utf-8")
    base = _base_email()
    rendered = render_illustrated_html(
        tmp_path,
        base,
        _two_topic_manifest(image, image, "after_topic_header"),
    )
    soup = BeautifulSoup(rendered, "html.parser")
    rows = soup.select('tr[data-reader-role="explanatory-illustration"]')

    for node in rows:
        frame = node.find("table")
        assert "border-left:3px solid #002fa7" in frame["style"]
        # Maintainer decision: no caption-to-item anchors and no card markers.
        assert node.find_all("a") == []
    # Rendering only adds illustration rows; every other row keeps the baseline markup.
    kept = [str(row) for row in soup.find("table").find_all("tr", recursive=False) if row not in rows]
    baseline_rows = [
        str(row) for row in BeautifulSoup(base, "html.parser").find("table").find_all("tr", recursive=False)
    ]
    assert kept == baseline_rows


def test_same_illustration_input_ignores_layout_note_and_binding_but_not_content() -> None:
    current = {
        "_task": {"id": "task-1", "input_digest": "stored-digest"},
        "items": [{"brief_item_id": "item-1", "topic_id": "tpn"}],
        "constraints": {"layout_policy": "old wording", "output_directory": "published-assets/run-1"},
    }

    reworded = {
        "items": [{"brief_item_id": "item-1", "topic_id": "tpn"}],
        "constraints": {"layout_policy": "new wording", "output_directory": "published-assets/run-1"},
    }
    assert _same_illustration_input(current, reworded)

    assert _same_illustration_input({"constraints": {}}, {"constraints": {"layout_policy": "first note"}})

    changed_item = {
        "items": [{"brief_item_id": "item-2", "topic_id": "tpn"}],
        "constraints": {"layout_policy": "new wording", "output_directory": "published-assets/run-1"},
    }
    assert not _same_illustration_input(current, changed_item)

    changed_constraint = {
        "items": [{"brief_item_id": "item-1", "topic_id": "tpn"}],
        "constraints": {"layout_policy": "new wording", "output_directory": "published-assets/run-2"},
    }
    assert not _same_illustration_input(current, changed_constraint)


def test_prepare_illustrations_keeps_an_applied_task_when_only_the_layout_note_changed(
    monkeypatch, tmp_path: Path
) -> None:
    class FakePipeline:
        def _apply_task(self, task):
            raise AssertionError("not used in this test")

        def _maybe_finalize_issue(self):
            raise AssertionError("not used in this test")

        def _maybe_prepare_illustrations(self):
            raise AssertionError("not used in this test")

    class FakeEmailService:
        def build(self, *args, **kwargs):
            raise AssertionError("not used in this test")

    monkeypatch.setattr(pipeline_module, "Pipeline", FakePipeline)
    monkeypatch.setattr(emailer_module, "EmailService", FakeEmailService)
    monkeypatch.setattr(demo_module, "_demo_output", lambda task_type, data: None)
    install_illustrated_publication()

    _write_ian_persona_fixture(tmp_path)
    run_id = "run-1"
    db = Database(tmp_path / "workspace" / "briefing.sqlite")
    db.init()
    db.create_run(run_id)
    run_dir = tmp_path / "workspace" / "runs" / run_id
    issue_path = run_dir / "issue" / "issue.json"

    def write_issue(title: str) -> None:
        write_json(
            issue_path,
            {"synthesis": {}, "items": [{"brief_item_id": "item-1", "topic_id": "tpn", "title": title}]},
        )

    write_issue("Final title")
    db.execute(
        "INSERT INTO issues(id,run_id,status,date_from,date_to,issue_json_path,created_at,updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (
            "issue-1",
            run_id,
            "DRAFT",
            "2026-12-01",
            "2026-12-14",
            str(issue_path.relative_to(tmp_path)),
            now_iso(),
            now_iso(),
        ),
    )
    pipeline = FakePipeline()
    pipeline.root = tmp_path
    pipeline.run_dir = run_dir
    pipeline.run_id = run_id
    pipeline.config = SimpleNamespace(settings={"visuals": {}})
    pipeline.db = db
    pipeline.tasks = TaskService(db, tmp_path, run_dir)

    FakePipeline._maybe_prepare_illustrations(pipeline)
    task = db.fetchone("SELECT * FROM tasks WHERE run_id=? AND task_type=?", (run_id, TASK_TYPE))
    # The task was applied while its input still carried the retired layout note.
    task_input_path = tmp_path / task["input_path"]
    task_input = read_json(task_input_path, {})
    task_input["constraints"]["layout_policy"] = "the only placement is before_topic; retired wording"
    # A task created under that wording also carries a binding digest computed from it.
    payload = {key: value for key, value in task_input.items() if key != TASK_BINDING_KEY}
    task_input[TASK_BINDING_KEY]["input_digest"] = stable_hash(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        length=32,
    )
    write_json(task_input_path, task_input)
    input_before = task_input_path.read_text(encoding="utf-8")
    db.execute("UPDATE tasks SET status='APPLIED' WHERE id=?", (task["id"],))
    db.update_run(run_id, stage="READY_TO_SEND")

    FakePipeline._maybe_prepare_illustrations(pipeline)

    assert db.fetchone("SELECT status FROM tasks WHERE id=?", (task["id"],))["status"] == "APPLIED"
    assert db.fetchone("SELECT stage FROM runs WHERE id=?", (run_id,))["stage"] == "READY_TO_SEND"
    assert task_input_path.read_text(encoding="utf-8") == input_before

    # A real change to what the Agent illustrates still reopens the task.
    write_issue("Revised title")
    FakePipeline._maybe_prepare_illustrations(pipeline)

    assert db.fetchone("SELECT status FROM tasks WHERE id=?", (task["id"],))["status"] == "PENDING"
    assert db.fetchone("SELECT stage FROM runs WHERE id=?", (run_id,))["stage"] == "AWAITING_ILLUSTRATIONS"


def test_renderer_places_each_topic_image_once_and_skips_unknown_topics(tmp_path: Path) -> None:
    tpn_first = tmp_path / "tpn.png"
    tpn_second = tmp_path / "tpn-duplicate.png"
    unknown = tmp_path / "unknown.png"
    for path in (tpn_first, tpn_second, unknown):
        path.write_text("fixture", encoding="utf-8")
    entries = [
        _generated(1, tpn_first, topic_id="tpn"),
        _generated(2, tpn_second, topic_id="tpn"),
        _generated(3, unknown, topic_id="nonexistent_topic"),
    ]

    rendered = render_illustrated_html(
        tmp_path,
        _base_email(),
        {"status": "complete", "illustrations": entries, "notes": []},
    )
    soup = BeautifulSoup(rendered, "html.parser")
    illustrations = soup.select('tr[data-reader-role="explanatory-illustration"]')

    assert len(illustrations) == 1
    assert illustrations[0]["data-illustration-slot"] == "after_topic_header:tpn"
    assert str(tpn_first.resolve()) == illustrations[0].find("img")["src"]


def test_schema_enforces_topic_scoped_policy_and_persona_for_generated_images() -> None:
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "schemas" / "illustrated-publication.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)

    generated = {
        "status": "complete",
        "illustrations": [
            {
                "concept_name": "concept-1",
                "status": "generated",
                "placement": "after_topic_header",
                "topic_id": "tpn",
                "bound_item_ids": ["item-1"],
                "generated_asset_path": "published-assets/demo/1.png",
                "published_asset_url": _published_url(1),
                "alt": "技术解释图",
                "caption": "解释独立技术机制。",
                "persona_used": True,
                "qa_notes": [],
            }
        ],
        "notes": [],
    }
    assert list(validator.iter_errors(generated)) == []

    # Stored manifests written before the slot moved must stay valid.
    retired_slot = json.loads(json.dumps(generated, ensure_ascii=False))
    retired_slot["illustrations"][0]["placement"] = "before_topic"
    assert list(validator.iter_errors(retired_slot)) == []

    unknown_slot = json.loads(json.dumps(generated, ensure_ascii=False))
    unknown_slot["illustrations"][0]["placement"] = "after_judgements"
    assert list(validator.iter_errors(unknown_slot))

    missing_topic = json.loads(json.dumps(generated, ensure_ascii=False))
    missing_topic["illustrations"][0]["topic_id"] = ""
    assert list(validator.iter_errors(missing_topic))

    missing_binding = json.loads(json.dumps(generated, ensure_ascii=False))
    missing_binding["illustrations"][0]["bound_item_ids"] = []
    assert list(validator.iter_errors(missing_binding))

    invalid = json.loads(json.dumps(generated, ensure_ascii=False))
    invalid["illustrations"][0]["persona_used"] = False
    assert list(validator.iter_errors(invalid))

    invalid_url = json.loads(json.dumps(generated, ensure_ascii=False))
    invalid_url["illustrations"][0]["published_asset_url"] = (
        "https://raw.githubusercontent.com/QiliangLi/technical-briefing-skill/main/image.png"
    )
    assert list(validator.iter_errors(invalid_url))

    release_url = json.loads(json.dumps(generated, ensure_ascii=False))
    release_url["illustrations"][0]["published_asset_url"] = (
        "https://github.com/QiliangLi/technical-briefing-skill/releases/download/"
        "illustrations-demo/image-1.png"
    )
    assert list(validator.iter_errors(release_url)) == []

    non_asset_release = json.loads(json.dumps(generated, ensure_ascii=False))
    non_asset_release["illustrations"][0]["published_asset_url"] = (
        "https://github.com/QiliangLi/technical-briefing-skill/releases/download/tag/readme.md"
    )
    assert list(validator.iter_errors(non_asset_release))


def test_renderer_skips_generated_image_without_required_persona(tmp_path: Path) -> None:
    image = tmp_path / "missing-persona.png"
    image.write_text("fixture", encoding="utf-8")
    rendered = render_illustrated_html(
        tmp_path,
        _base_email(),
        {"status": "partial", "illustrations": [_generated(1, image, persona_used=False)], "notes": []},
    )
    soup = BeautifulSoup(rendered, "html.parser")

    assert not soup.select('tr[data-reader-role="explanatory-illustration"]')
    assert "本期判断" in soup.get_text(" ", strip=True)


def test_empty_manifest_keeps_readable_baseline_without_images(tmp_path: Path) -> None:
    rendered = render_illustrated_html(
        tmp_path,
        _base_email(),
        {"status": "fallback_to_text", "illustrations": [], "notes": []},
    )
    soup = BeautifulSoup(rendered, "html.parser")

    assert not soup.select('tr[data-reader-role="explanatory-illustration"]')
    assert soup.find("a", id="topic-tpn") is not None
    assert "本期判断" in soup.get_text(" ", strip=True)


def test_illustration_input_reads_only_finalized_issue_document_and_ian_persona(tmp_path: Path) -> None:
    expected_references = _write_ian_persona_fixture(tmp_path)
    issue_path = tmp_path / "workspace" / "runs" / "demo" / "issue" / "issue.json"
    issue_data = {
        "synthesis": {
            "headline": "immutable synthesis",
            "judgements": [{"title": "判断", "body": "正文。", "evidence_item_ids": ["item-1"]}],
        },
        "items": [
            {
                "brief_item_id": "item-1",
                "item_role": "core",
                "topic_id": "tpn",
                "direction_id": "kv_transfer",
                "title": "Final title",
                "score": 88.5,
                "core_conclusion": "Final conclusion.",
                "mechanism": "Final mechanism.",
                "result": "Final result.",
                "boundary": "Final boundary.",
                "project_relevance": "Final relevance.",
            }
        ],
    }
    write_json(issue_path, issue_data)
    pipeline = SimpleNamespace(
        root=tmp_path,
        run_dir=tmp_path / "workspace" / "runs" / "demo",
        config=SimpleNamespace(settings={"visuals": {}}),
    )

    payload = _illustration_input(
        pipeline,
        {"id": "issue-1", "issue_json_path": str(issue_path.relative_to(tmp_path))},
    )

    assert payload["synthesis"]["headline"] == "immutable synthesis"
    assert payload["items"][0]["title"] == "Final title"
    assert payload["items"][0]["score"] == 88.5
    assert payload["items"][0]["in_issue_judgements"] is True
    constraints = payload["constraints"]
    assert constraints["issue_document_is_immutable"] is True
    assert constraints["illustration_style_skill"] == IAN_STYLE_SKILL
    assert constraints["persona_overlay_path"] == "assets/persona/ian-qiliang/overlay.md"
    assert constraints["persona_reference_manifest_path"] == "assets/persona/ian-qiliang/reference-manifest.yaml"
    assert constraints["persona_reference_paths"] == expected_references
    assert "layout_policy" in constraints
    assert "after_topic_header" in constraints["layout_policy"]
    assert "persona_spec_path" not in constraints
    assert "persona_reference_path" not in constraints


def test_ian_persona_contract_fails_closed_when_required_anchor_is_missing(tmp_path: Path) -> None:
    references = _write_ian_persona_fixture(tmp_path)
    (tmp_path / references["action_anchor"]).unlink()

    with pytest.raises(RuntimeError, match="action_anchor"):
        _ian_persona_contract(tmp_path, {})


def test_committed_ian_reference_manifest_points_to_existing_images() -> None:
    root = Path(__file__).resolve().parents[1]
    manifest_path = root / "assets" / "persona" / "ian-qiliang" / "reference-manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))

    assert manifest["base_skill"] == IAN_STYLE_SKILL
    for key in ("identity_anchor", "action_anchor", "wide_scene_anchor"):
        reference = root / manifest[key]["path"]
        assert reference.is_file(), f"missing committed Ian persona reference: {reference}"


def test_host_execution_policy_routes_claude_code_through_codex_plugin() -> None:
    policy = _host_execution_policy()

    assert policy["default"] == "api_direct"
    assert policy["api_direct"]["mode"] == "api_direct"
    assert policy["api_direct"]["client"] == "python -m briefing_skill.image_api"
    assert policy["codex"]["mode"] == "direct"
    assert policy["claude_code"] == {
        "mode": "delegate_via_codex_plugin_cc",
        "plugin_repository": "openai/codex-plugin-cc",
        "subagent_type": "codex:codex-rescue",
        "routing_flags": ["--fresh", "--wait"],
        "delegate_entire_task": True,
        "same_checkout": True,
        "fallback_only_after_bridge_failure": True,
    }


def test_prompt_does_not_treat_missing_native_claude_image_generation_as_fallback() -> None:
    root = Path(__file__).resolve().parents[1]
    prompt = (root / "prompts" / "illustrated-publication.md").read_text(encoding="utf-8")

    assert "codex:codex-rescue" in prompt
    assert "--fresh --wait" in prompt
    assert "not** a reason to return `fallback_to_text`" in prompt
    assert "Delegate the **entire current `illustrated_publication` task once**" in prompt


def test_prompt_uses_ian_only_and_separates_guizang_layout_from_image_generation() -> None:
    root = Path(__file__).resolve().parents[1]
    prompt = (root / "prompts" / "illustrated-publication.md").read_text(encoding="utf-8")

    assert "ian-xiaohei-illustrations" in prompt
    assert "persona_overlay_path" in prompt
    assert "persona_reference_manifest_path" in prompt
    assert "Do **not** use Guizang Material Illustration" in prompt
    assert "Guizang remains relevant only to the existing HTML/card presentation contract" in prompt
    assert "assets/persona/reference.jpg" in prompt


def _gate_input() -> dict:
    return {
        "items": [
            {"brief_item_id": "tpn-1", "topic_id": "tpn"},
            {"brief_item_id": "tpn-2", "topic_id": "tpn"},
            {"brief_item_id": "agent-1", "topic_id": "agent_acceleration"},
        ]
    }


def _gate_output(topic_id: str = "tpn", bound: list[str] | None = None) -> dict:
    return {
        "status": "complete",
        "illustrations": [
            {
                "concept_name": "概念",
                "status": "generated",
                "placement": "after_topic_header",
                "topic_id": topic_id,
                "bound_item_ids": bound if bound is not None else ["tpn-1"],
                "generated_asset_path": "published-assets/demo/1.png",
                "published_asset_url": _published_url(1),
                "alt": "技术解释图",
                "caption": "综合条目的机制。",
                "persona_used": True,
                "qa_notes": [],
            }
        ],
        "notes": [],
    }


def test_publication_gate_accepts_one_bound_image_per_topic() -> None:
    from briefing_skill.tasks import illustrated_publication_validation_errors

    assert illustrated_publication_validation_errors(_gate_output(), _gate_input()) == []


def test_publication_gate_rejects_second_image_for_same_topic() -> None:
    from briefing_skill.tasks import illustrated_publication_validation_errors

    output = _gate_output()
    output["illustrations"].append(_gate_output()["illustrations"][0])
    errors = illustrated_publication_validation_errors(output, _gate_input())
    assert any("at most one generated illustration per topic" in error for error in errors)


def test_publication_gate_rejects_unknown_topic_and_cross_topic_binding() -> None:
    from briefing_skill.tasks import illustrated_publication_validation_errors

    unknown_topic = illustrated_publication_validation_errors(_gate_output(topic_id="media"), _gate_input())
    assert any("does not exist in the issue items" in error for error in unknown_topic)

    cross_topic = illustrated_publication_validation_errors(_gate_output(bound=["agent-1"]), _gate_input())
    assert any("must belong to topic" in error for error in cross_topic)

    unbound = _gate_output(bound=[])
    errors = illustrated_publication_validation_errors(unbound, _gate_input())
    assert any("bound_item_ids is required" in error for error in errors)


def test_publication_gate_allows_zero_images() -> None:
    from briefing_skill.tasks import illustrated_publication_validation_errors

    empty = {"status": "fallback_to_text", "illustrations": [], "notes": []}
    assert illustrated_publication_validation_errors(empty, _gate_input()) == []


def test_prompt_states_the_topic_scoped_selection_policy() -> None:
    root = Path(__file__).resolve().parents[1]
    prompt = (root / "prompts" / "illustrated-publication.md").read_text(encoding="utf-8")

    assert "at most one image per topic" in prompt
    assert "zero or one" in prompt
    assert "in_issue_judgements" in prompt
    assert "after_judgements" not in prompt

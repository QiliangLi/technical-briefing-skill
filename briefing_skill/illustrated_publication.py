from __future__ import annotations

import html as html_lib
import json
from pathlib import Path
from typing import Any

from .tasks import TASK_BINDING_KEY
from .utils import now_iso, read_json, stable_hash, write_json


TASK_TYPE = "illustrated_publication"
MANIFEST_RELATIVE_PATH = Path("illustrations") / "manifest.json"
IAN_STYLE_SKILL = "ian-xiaohei-illustrations"
IAN_OVERLAY_PATH = Path("assets/persona/ian-qiliang/overlay.md")
IAN_REFERENCE_MANIFEST_PATH = Path("assets/persona/ian-qiliang/reference-manifest.yaml")
IAN_REFERENCE_KEYS = ("identity_anchor", "action_anchor", "wide_scene_anchor")


def _is_remote_asset(value: str) -> bool:
    return value.startswith(("http://", "https://", "data:", "cid:"))


def _asset_src(root: Path, value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if _is_remote_asset(raw):
        return raw
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        return None
    return str(path.resolve())


def _illustration_row(item: dict[str, Any], src: str, index: int) -> str:
    alt = html_lib.escape(str(item.get("alt") or item.get("concept_name") or "技术解释图"), quote=True)
    caption = html_lib.escape(str(item.get("caption") or ""), quote=False)
    concept = html_lib.escape(str(item.get("concept_name") or f"illustration-{index}"), quote=True)
    persona = "1" if bool(item.get("persona_used")) else "0"
    return (
        f'<tr data-reader-role="explanatory-illustration" data-illustration-concept="{concept}" '
        f'data-persona-used="{persona}"><td class="pad-x" style="padding:6px 28px 18px">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="background:#fff;border:1px solid #d2d2cc;border-left:3px solid #002fa7">'
        '<tr><td align="center" '
        'style="padding:0;text-align:center">'
        f'<img alt="{alt}" src="{html_lib.escape(src, quote=True)}" '
        'style="display:block;width:100%;max-width:664px;height:auto;border:0;margin:0 auto" width="664"/>'
        '</td></tr>'
        + (
            '<tr><td style="padding:9px 12px 10px;background:#f0f1ed;border-top:1px solid #deded8;'
            'font-size:12px;line-height:1.5;color:#444"><b style="color:#002fa7">读图</b>　'
            f'{caption}</td></tr>'
            if caption
            else ""
        )
        + '</table></td></tr>'
    )


def _is_illustration_row(node) -> bool:
    return bool(node is not None and node.get("data-reader-role") == "explanatory-illustration")


def _insert_in_slot(fragment, mode: str, target, slot_name: str) -> bool:
    """Insert only when the slot cannot create an adjacent illustration pair."""

    if target is None:
        return False
    if mode == "before":
        if _is_illustration_row(target.find_previous_sibling("tr")):
            return False
        target.insert_before(fragment)
    else:
        if _is_illustration_row(target.find_next_sibling("tr")):
            return False
        target.insert_after(fragment)
    fragment["data-illustration-slot"] = slot_name
    return True


def render_illustrated_html(root: Path, base_html: str, manifest: dict[str, Any]) -> str:
    """Place each topic's single generated image directly below its topic header.

    The Agent decides which topics deserve one synthesizing image; Python owns the
    layout. Task validation already caps the manifest at one image per topic, so
    rendering reduces to honoring each topic slot. The image sits between its topic
    header and the topic's first card row, so a reader meets it as that topic's
    figure rather than as a trailing image of the previous topic. ``placement`` is
    not consulted: a manifest written for the retired ``before_topic`` slot renders
    the same way. An image whose topic anchor is missing is skipped, and final
    provenance validation fails because the manifest and DOM no longer match.
    """

    prepared: list[tuple[int, dict[str, Any], str]] = []
    for index, item in enumerate(manifest.get("illustrations") or [], 1):
        if str(item.get("status") or "") != "generated":
            continue
        if item.get("persona_used") is not True:
            continue
        src = _asset_src(root, item.get("generated_asset_path"))
        if src:
            prepared.append((index, item, src))
    if not prepared:
        return base_html

    from bs4 import BeautifulSoup

    soup = BeautifulSoup(base_html, "html.parser")
    topic_rows: dict[str, Any] = {}
    for anchor in soup.select('a[id^="topic-"]'):
        topic_id = str(anchor.get("id") or "").removeprefix("topic-")
        row = anchor.find_parent("tr")
        if topic_id and row is not None and topic_id not in topic_rows:
            topic_rows[topic_id] = row

    used_topic_slots: set[str] = set()
    for index, item, src in prepared:
        topic_id = str(item.get("topic_id") or "").strip()
        if not topic_id or topic_id in used_topic_slots:
            continue
        target = topic_rows.get(topic_id)
        if target is None:
            continue
        fragment = BeautifulSoup(_illustration_row(item, src, index), "html.parser").find("tr")
        if fragment is None:
            continue
        if _insert_in_slot(fragment, "after", target, f"after_topic_header:{topic_id}"):
            used_topic_slots.add(topic_id)
    return str(soup)


def _same_illustration_input(current_input: dict[str, Any], input_data: dict[str, Any]) -> bool:
    """Compare an existing illustration task input with a freshly built one.

    The task-binding key and ``constraints.layout_policy`` are ignored. The layout
    note only tells the Agent where Python puts a finished image, so rewording it
    must not make an applied illustration task stale and force image regeneration
    on an unsent run.
    """

    def digest(value: dict[str, Any]) -> str:
        payload = {key: item for key, item in value.items() if key != TASK_BINDING_KEY}
        constraints = dict(payload.get("constraints") or {})
        constraints.pop("layout_policy", None)
        payload["constraints"] = constraints
        return stable_hash(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            length=32,
        )

    return digest(current_input) == digest(input_data)


def build_illustrated_email(service, run_id: str, base_path: Path) -> Path:
    run_dir = service.root / "workspace" / "runs" / run_id
    manifest = read_json(run_dir / MANIFEST_RELATIVE_PATH, {"status": "fallback_to_text", "illustrations": []})
    illustrated = render_illustrated_html(
        service.root,
        base_path.read_text(encoding="utf-8"),
        manifest,
    )
    path = run_dir / "email-illustrated.html"
    path.write_text(illustrated, encoding="utf-8")
    return path


def _host_execution_policy() -> dict[str, Any]:
    return {
        "default": "api_direct",
        "api_direct": {
            "mode": "api_direct",
            "client": "python -m briefing_skill.image_api",
            "config": "config/settings.yaml image_api",
            "instruction": "Default host path since 2026-10: generate each selected image via the OpenAI-compatible image API with persona reference anchors; endpoint order, retries, and key handling are owned by briefing_skill/image_api.py.",
        },
        "codex": {
            "mode": "direct",
            "instruction": "Use the current Codex host image-generation capability directly; do not add a delegation layer.",
        },
        "claude_code": {
            "mode": "delegate_via_codex_plugin_cc",
            "plugin_repository": "openai/codex-plugin-cc",
            "subagent_type": "codex:codex-rescue",
            "routing_flags": ["--fresh", "--wait"],
            "delegate_entire_task": True,
            "same_checkout": True,
            "fallback_only_after_bridge_failure": True,
        },
    }


def _repo_file(root: Path, value: str | Path, label: str) -> str:
    """Return a verified repository-relative file path or fail closed."""

    relative = Path(str(value))
    if relative.is_absolute():
        raise RuntimeError(f"{label} must be repository-relative: {relative}")
    root_resolved = root.resolve()
    target = (root / relative).resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise RuntimeError(f"{label} escapes the repository root: {relative}")
    if not target.is_file():
        raise RuntimeError(f"{label} does not exist: {relative}")
    return relative.as_posix()


def _ian_persona_contract(root: Path, visuals: dict[str, Any] | None = None) -> dict[str, Any]:
    """Load the sole active illustration style/persona contract and verify its anchors."""

    import yaml

    settings = dict(visuals or {})
    style_skill = str(settings.get("illustration_style_skill") or IAN_STYLE_SKILL).strip()
    if style_skill != IAN_STYLE_SKILL:
        raise RuntimeError(
            f"Illustrated publication supports only {IAN_STYLE_SKILL}; got {style_skill or '<empty>'}"
        )

    overlay_path = _repo_file(
        root,
        settings.get("persona_overlay") or IAN_OVERLAY_PATH,
        "Ian persona overlay",
    )
    manifest_path = _repo_file(
        root,
        settings.get("persona_reference_manifest") or IAN_REFERENCE_MANIFEST_PATH,
        "Ian persona reference manifest",
    )
    manifest = yaml.safe_load((root / manifest_path).read_text(encoding="utf-8")) or {}
    if str(manifest.get("base_skill") or "").strip() != IAN_STYLE_SKILL:
        raise RuntimeError(
            f"Ian persona reference manifest must bind base_skill={IAN_STYLE_SKILL}"
        )

    references: dict[str, str] = {}
    for key in IAN_REFERENCE_KEYS:
        entry = manifest.get(key) or {}
        reference_path = str(entry.get("path") or "").strip()
        if not reference_path:
            raise RuntimeError(f"Ian persona reference manifest is missing {key}.path")
        references[key] = _repo_file(root, reference_path, f"Ian persona {key}")

    return {
        "illustration_style_skill": IAN_STYLE_SKILL,
        "persona_overlay_path": overlay_path,
        "persona_reference_manifest_path": manifest_path,
        "persona_reference_paths": references,
        "image_style_policy": (
            "ian_only; Guizang is retained only for HTML/card layout and must not be used "
            "as an image-generation or persona style"
        ),
        "persona_reference_policy": (
            "reference-manifest anchors are authoritative; do not substitute a generic, "
            "Guizang, or unreferenced character when an anchor is missing"
        ),
    }


def _illustration_input(pipeline, issue: dict[str, Any]) -> dict[str, Any]:
    """Build illustration input only from the finalized immutable IssueDocument."""

    issue_path = str(issue.get("issue_json_path") or "")
    if not issue_path:
        raise RuntimeError("Illustrated publication requires a finalized IssueDocument")
    issue_data = read_json(pipeline.root / issue_path, {})
    judgement_item_ids = {
        str(item_id)
        for judgement in (issue_data.get("synthesis") or {}).get("judgements") or []
        for item_id in judgement.get("evidence_item_ids") or []
    }
    items = [
        {
            "brief_item_id": item.get("brief_item_id"),
            "item_role": item.get("item_role") or "core",
            "topic_id": item.get("topic_id"),
            "direction_id": item.get("direction_id"),
            "title": item.get("title"),
            "score": item.get("score"),
            "in_issue_judgements": str(item.get("brief_item_id")) in judgement_item_ids,
            "core_conclusion": item.get("core_conclusion"),
            "mechanism": item.get("mechanism"),
            "result": item.get("result") or item.get("evidence_summary"),
            "boundary": item.get("boundary"),
            "project_relevance": item.get("project_relevance"),
        }
        for item in issue_data.get("items") or []
    ]
    visuals = dict(pipeline.config.settings.get("visuals") or {})
    persona_contract = _ian_persona_contract(pipeline.root, visuals)
    run_id = str(getattr(pipeline, "run_id", Path(pipeline.run_dir).name))
    return {
        "issue_id": issue["id"],
        "synthesis": issue_data.get("synthesis") or {},
        "items": items,
        "constraints": {
            "issue_document_is_immutable": True,
            "illustration_count_policy": "at most one image per topic and zero is allowed; a topic image synthesizes its key items (score plus issue-judgement membership) rather than illustrating arbitrary concepts; total images never exceed the number of topics",
            "persona_required_for_generated_images": True,
            "layout_policy": "the only placement for new manifests is after_topic_header; Python inserts each topic's image directly below that topic's header and above its first card row, so the reader meets it as that topic's figure",
            "aspect_ratio": "1.9:1",
            **persona_contract,
            # Publication assets must live outside workspace/runs so the final
            # email can reference stable, commit-pinned URLs after publication.
            "output_directory": str(Path("published-assets") / run_id),
            "base_email_name": "email.html",
            "illustrated_email_name": "email-illustrated.html",
            "host_execution_policy": _host_execution_policy(),
        },
    }


def install_illustrated_publication() -> None:
    """Finalize text, render the baseline, then run illustration as enhancement."""

    from . import demo
    from .emailer import EmailService
    from .pipeline import Pipeline

    if getattr(Pipeline, "_illustrated_publication_installed", False):
        return

    original_apply = Pipeline._apply_task
    original_finalize = Pipeline._maybe_finalize_issue
    # Captured before no_human_review is installed: this is the fully decorated
    # deterministic baseline renderer, without final release promotion.
    original_build = EmailService.build

    def apply_task(self, task: dict[str, Any]) -> None:
        if task["task_type"] != TASK_TYPE:
            return original_apply(self, task)
        write_json(self.run_dir / MANIFEST_RELATIVE_PATH, self.tasks.read_result(task))

    Pipeline._apply_task = apply_task

    def prepare_illustrations(self) -> None:
        issue = self.db.fetchone("SELECT * FROM issues WHERE run_id=?", (self.run_id,))
        if not issue or not issue.get("issue_json_path"):
            return
        input_data = _illustration_input(self, issue)
        existing = self.db.fetchone(
            "SELECT 1 FROM tasks WHERE run_id=? AND task_type=? AND entity_id=?",
            (self.run_id, TASK_TYPE, issue["id"]),
        )
        task = self.db.fetchone(
            "SELECT * FROM tasks WHERE run_id=? AND task_type=? AND entity_id=?",
            (self.run_id, TASK_TYPE, issue["id"]),
        )
        if task:
            current_input = read_json(self.root / task["input_path"], {})
            if _same_illustration_input(current_input, input_data):
                return
        if existing:
            replace_existing = True
        else:
            replace_existing = False
        self.tasks.create(
            self.run_id,
            TASK_TYPE,
            issue["id"],
            input_data,
            prompt="illustrated-publication.md",
            schema="illustrated-publication.schema.json",
            priority=95,
            replace_existing=replace_existing,
        )
        self.db.update_run(self.run_id, stage="AWAITING_ILLUSTRATIONS")

    Pipeline._maybe_prepare_illustrations = prepare_illustrations

    def finalize_issue(self) -> None:
        # The immutable factual/text issue is finalized without waiting for image work.
        original_finalize(self)
        issue = self.db.fetchone("SELECT * FROM issues WHERE run_id=?", (self.run_id,))
        if not issue or not issue.get("issue_json_path"):
            return

        # Render the baseline immediately from the finalized IssueDocument. This call
        # intentionally bypasses the later no_human_review release wrapper.
        baseline = self.run_dir / "email.html"
        if not baseline.is_file():
            email = EmailService(self.root, self.config, self.db)
            original_build(email, self.run_id, status_after="READY_FOR_RENDER")

        # Only after issue.json + email.html exist may the visual enhancement begin.
        self._maybe_prepare_illustrations()

    Pipeline._maybe_finalize_issue = finalize_issue

    def build(self, run_id: str, *args, **kwargs):
        # Rebuild the deterministic baseline from the immutable IssueDocument so final
        # publication always derives from current structured state.
        base_path = original_build(self, run_id, *args, **kwargs)
        issue = self.db.fetchone("SELECT * FROM issues WHERE run_id=?", (run_id,))
        if not issue:
            return base_path
        task = self.db.fetchone(
            "SELECT * FROM tasks WHERE run_id=? AND task_type=? AND entity_id=?",
            (run_id, TASK_TYPE, issue["id"]),
        )
        if task and task.get("status") != "APPLIED":
            raise RuntimeError(
                "Baseline email.html is ready, but illustrated publication is still pending; "
                "complete the illustration task before final validation/send"
            )
        if task and not (self.root / "workspace" / "runs" / run_id / MANIFEST_RELATIVE_PATH).is_file():
            raise RuntimeError("Illustrated publication task was applied without illustrations/manifest.json")

        illustrated_path = build_illustrated_email(self, run_id, base_path)
        self.db.execute(
            "UPDATE issues SET email_path=?,updated_at=? WHERE id=?",
            (str(illustrated_path.relative_to(self.root)), now_iso(), issue["id"]),
        )
        return illustrated_path

    EmailService.build = build

    original_demo_output = demo._demo_output

    def demo_output(task_type: str, data: dict[str, Any]):
        if task_type == TASK_TYPE:
            return {
                "status": "fallback_to_text",
                "illustrations": [],
                "notes": [
                    "Offline demo validates the mandatory dual-HTML publication contract without invoking image generation."
                ],
            }
        return original_demo_output(task_type, data)

    demo._demo_output = demo_output
    Pipeline._illustrated_publication_installed = True

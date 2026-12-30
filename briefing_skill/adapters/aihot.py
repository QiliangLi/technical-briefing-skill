from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ..config import ConfigBundle
from ..db import Database
from ..http import HttpClient
from ..utils import (
    canonicalize_url,
    content_hash,
    now_iso,
    read_json,
    stable_hash,
    unique_preserve,
    write_json,
    write_json_atomic,
)
from .base import CollectedItem

LOGGER = logging.getLogger(__name__)

# Bump when lane coverage, freeze layout, or ledger fields change so a stale
# freeze file from an older connector is refetched instead of replayed.
AIHOT_CONNECTOR_VERSION = 3
AIHOT_PROVIDER = "aihot"

# While a client address is over its hourly quota the upstream answers 566/567
# without Retry-After and keeps doing so for an hour. A retry would only spend
# more of the blocked window, so these statuses come back on the first try.
AIHOT_QUOTA_BLOCK_STATUSES = (566, 567)
# ``source_state`` key holding the request timestamps sent from this address in
# the last hour; the quota belongs to the address, not to a run, so supplements
# and resumes in the same hour share the same budget.
AIHOT_REQUEST_LOG_KEY = "aihot:request_log"

# Public copy may only come from these upstream fields. `reason` is the AI Hot
# editorial recommendation: internal ordering/ledger only, never reader copy.
PUBLIC_SUMMARY_FIELDS = ("summary", "description")

# Copy variants are preferred in this lane order when several lanes carry the
# same item but only some have a usable Chinese complete-sentence summary.
VARIANT_LANE_PREFERENCE = ("selected", "daily", "all", "paper")

# Upstream item/story identities are only taken from officially returned links.
AIHOT_ITEM_ID_RE = re.compile(r"/items/([A-Za-z0-9_-]+)")
AIHOT_STORY_ID_RE = re.compile(r"/story/([A-Za-z0-9_-]+)")


def _hash_text(value: Any) -> str | None:
    text_value = str(value or "")
    return f"sha256:{content_hash(text_value)}" if text_value else None


def _raw_payload_sha(raw: dict[str, Any]) -> str:
    return "sha256:" + content_hash(json.dumps(raw, ensure_ascii=False, sort_keys=True))


def expected_ledger_records(freeze: dict[str, Any], run_id: str) -> dict[str, dict[str, Any]] | None:
    """The exact audit rows the frozen input requires in radar_upstream_records.

    Mirrors ``_record_upstream`` field by field (full lane key, daily
    enrichment, identity extraction, hashes), so the release gate can
    compare the database both directions — no missing and no extra rows —
    and verify each row's content instead of trusting record ids. ``None``
    when there is no frozen input.
    """
    if not freeze:
        return None
    expected: dict[str, dict[str, Any]] = {}
    for lane_key, lane in (freeze.get("lanes") or {}).items():
        payload = lane.get("payload") if isinstance(lane, dict) else None
        if not isinstance(payload, dict):
            continue
        lane_key = str(lane_key)
        lane_type = lane_key.split(":", 1)[0]
        report = payload.get("report") if isinstance(payload.get("report"), dict) else None
        daily_date = str((report or {}).get("date") or "")
        observations: list[tuple[dict[str, Any], str]] = []
        for raw in payload.get("items") or payload.get("data") or []:
            if isinstance(raw, dict):
                observations.append((raw, ""))
        for section in (report or {}).get("sections") or []:
            label = str(section.get("label") or section.get("title") or "").strip()
            for raw in section.get("items") or []:
                if isinstance(raw, dict):
                    observations.append((raw, label))
        for raw, section_label in observations:
            observed = enrich_daily_entry(raw, section_label, daily_date) if lane_type == "daily" else raw
            links = observed.get("links") or {}
            original = str(links.get("original") or observed.get("url") or "")
            aihot_url = str(links.get("aihot") or observed.get("permalink") or "")
            canonical = canonicalize_url(original)
            item_id = upstream_item_id(observed)
            title = str(observed.get("title") or observed.get("originalTitle") or "")
            summary = str(observed.get("summary") or observed.get("description") or "")
            if not (item_id or canonical or title):
                continue
            record_id = stable_hash(run_id, "aihot-upstream", lane_key, item_id or canonical or title)
            expected[record_id] = {
                "record_id": record_id,
                "run_id": run_id,
                "provider": AIHOT_PROVIDER,
                "upstream_lane": lane_type,
                "lane_key": lane_key,
                "upstream_item_id": item_id or None,
                "upstream_story_id": upstream_story_id(observed) or None,
                "upstream_url": aihot_url or None,
                "original_url": original or None,
                "canonical_original_url": canonical or None,
                "title_hash": _hash_text(title),
                "summary_hash": _hash_text(summary),
                "raw_payload_sha": _raw_payload_sha(observed),
            }
    return expected


def upstream_item_id(raw: dict[str, Any]) -> str:
    direct = str(raw.get("publicId") or raw.get("id") or "").strip()
    if direct:
        return direct
    aihot_url = (raw.get("links") or {}).get("aihot") if isinstance(raw.get("links"), dict) else None
    match = AIHOT_ITEM_ID_RE.search(str(aihot_url or ""))
    return match.group(1) if match else ""


def upstream_story_id(raw: dict[str, Any]) -> str:
    links = raw.get("links") if isinstance(raw.get("links"), dict) else {}
    for value in (links.get("story"), links.get("aihot")):
        match = AIHOT_STORY_ID_RE.search(str(value or ""))
        if match:
            return match.group(1)
    return ""


def enrich_daily_entry(raw: dict[str, Any], label: str, daily_date: str) -> dict[str, Any]:
    """Internal annotations added to a daily observation.

    The daily date is the recall window, never the original publication
    date. Shared by collection and by expected-ledger derivation so the
    audit projection and the database row stay byte-comparable.
    """
    entry = dict(raw)
    if label:
        entry["daily_section"] = label
    if daily_date:
        entry["daily_date"] = daily_date
    return entry


def _summary_variant(raw: dict[str, Any]) -> dict[str, str] | None:
    """The one public copy candidate this raw item contributes, if any."""
    for field in PUBLIC_SUMMARY_FIELDS:
        text = " ".join(str(raw.get(field) or "").split())
        if text:
            return {"source_field": field, "summary": text}
    return None


class AIHotQuotaBlocked(RuntimeError):
    """The upstream refused a request because this address is over its hourly quota."""


class AIHotQuotaExceeded(RuntimeError):
    """The client-side budget has no free request slot within the allowed wait."""


class _HourlyRequestBudget:
    """Client-side mirror of AI HOT's published per-address quota.

    AI HOT counts 150 requests per hour per address across its API, RSS and
    Markdown endpoints, blocks the address for an hour once that is exceeded,
    and answers 429 above roughly 60 requests a minute. The lane plan needs
    about 170 requests per run, so instead of tripping the block the collector
    records every request it really sends, keeps a reserve for probes that do
    not pass through this code, and waits for the oldest request to leave the
    rolling hour before sending the next one. The window is assumed to roll:
    waiting for our own oldest timestamp is safe whether the upstream counts a
    rolling hour or a fixed one.
    """

    def __init__(
        self,
        *,
        hourly_limit: int,
        reserve: int,
        per_minute_limit: int,
        max_wait_seconds: float,
        sent_at: list[float] | None = None,
        blocked_until: float | None = None,
        on_change: Callable[[], None] | None = None,
    ):
        self.hourly_limit = int(hourly_limit)
        self.reserve = max(0, int(reserve))
        self.per_minute_limit = max(1, int(per_minute_limit))
        self.max_wait_seconds = max(0.0, float(max_wait_seconds))
        self.sent_at = sorted(float(value) for value in sent_at or [])
        self.blocked_until = float(blocked_until) if blocked_until else None
        self.on_change = on_change
        self.waited_seconds = 0.0

    @property
    def hourly_budget(self) -> int:
        return max(1, self.hourly_limit - self.reserve)

    def _prune(self, now: float) -> None:
        horizon = now - 3600.0
        self.sent_at = [value for value in self.sent_at if value > horizon]
        if self.blocked_until is not None and self.blocked_until <= now:
            self.blocked_until = None

    def acquire(self) -> None:
        """Block until one request may be sent, then count it.

        Raises ``AIHotQuotaExceeded`` when the next free slot lies beyond the
        allowed wait, so the caller can fail the remaining lanes without
        sending anything. A sleep is always a fraction of a second longer than
        the slot needs, never shorter.
        """
        while True:
            now = time.time()
            self._prune(now)
            ready_at = now
            if len(self.sent_at) >= self.hourly_budget:
                ready_at = max(ready_at, self.sent_at[0] + 3600.0)
            minute = [value for value in self.sent_at if value > now - 60.0]
            if len(minute) >= self.per_minute_limit:
                ready_at = max(ready_at, minute[0] + 60.0)
            if self.blocked_until is not None:
                ready_at = max(ready_at, self.blocked_until)
            wait = ready_at - now
            if wait <= 0:
                break
            if wait > self.max_wait_seconds - self.waited_seconds:
                raise AIHotQuotaExceeded(
                    f"next free request slot is {wait:.0f}s away, beyond the allowed wait of "
                    f"{self.max_wait_seconds:.0f}s ({len(self.sent_at)}/{self.hourly_budget} requests "
                    f"used this hour, {self.waited_seconds:.0f}s already waited)"
                )
            LOGGER.info(
                "AI HOT hourly budget used (%d/%d); waiting %.0fs for a free request slot",
                len(self.sent_at),
                self.hourly_budget,
                wait,
            )
            time.sleep(wait + 0.05)
            self.waited_seconds += wait
        self.sent_at.append(time.time())
        if self.on_change is not None:
            self.on_change()

    def mark_blocked(self, seconds: float) -> None:
        self.blocked_until = time.time() + float(seconds)
        if self.on_change is not None:
            self.on_change()


class AIHotCollector:
    """AI HOT v1 multi-lane collector.

    Lanes: ``selected`` (24h editor picks), ``all``/``paper`` (per-direction
    keyword queries), ``daily`` (daily report items) and ``hot`` (hot-topic
    ranks). The hot lane never publishes cards by itself; it only adds
    rank/story identity to items seen in other lanes.

    Every run freezes the full lane plan plus responses under the run
    directory; a valid freeze replays every lane offline (a lane missing from
    a valid freeze is an error, never a live request). A 304 response replays
    the cached body from ``source_state`` so unchanged content is still
    materialized into the new run. Individual lane failures never discard the
    results of lanes that already succeeded; only a total provider failure
    raises. All lane observations land in ``radar_upstream_records`` with the
    full lane key/query context for internal traceability.

    Live requests stay inside the upstream's per-address quota (see
    ``_HourlyRequestBudget``): the system lanes (selected, daily, hot) go
    first, every request is counted against a rolling hour and paced per
    minute, and lanes beyond the hourly budget wait for the window to free a
    slot instead of tripping the one-hour block. When the upstream still
    answers 566/567, or the wait would exceed ``overflow_wait_minutes``, the
    remaining lanes are recorded as not attempted and no further request is
    sent in that hour.
    """

    def __init__(
        self,
        config: ConfigBundle,
        db: Database,
        http: HttpClient,
        *,
        run_id: str = "",
        run_dir: Path | None = None,
    ):
        self.config = config
        self.db = db
        self.http = http
        self.source = next(s for s in config.source_list() if s.get("id") == "aihot")
        self.run_id = run_id
        self.run_dir = run_dir
        self.endpoint = self.source["endpoint"]
        self.api_base = str(self.source.get("api_base") or re.sub(r"/items$", "", self.endpoint))
        self.freeze_path = run_dir / "source-cache" / "aihot" / "freeze.json" if run_dir else None
        self._frozen_lanes: dict[str, dict[str, Any]] | None = None
        self._lane_fetches: dict[str, dict[str, Any]] = {}
        self._upstream_records: dict[str, dict[str, Any]] = {}
        rate_limit = self.source.get("rate_limit") or {}
        self._rate_limit = {
            "hourly_request_limit": int(rate_limit.get("hourly_request_limit", 150)),
            "hourly_reserve": int(rate_limit.get("hourly_reserve", 5)),
            "per_minute_limit": int(rate_limit.get("per_minute_limit", 55)),
            "overflow_wait_minutes": float(rate_limit.get("overflow_wait_minutes", 65)),
        }
        self._budget: _HourlyRequestBudget | None = None
        self._quota_stop: str | None = None

    # ------------------------------------------------------------------ plan

    def _planned_lanes(self) -> list[dict[str, Any]]:
        """Deterministic lane plan derived only from versioned config."""
        lanes: list[dict[str, Any]] = []
        base_limit = int(self.source.get("base_selected_limit", 50))
        lanes.append(
            {
                "key": "selected",
                "lane": "selected",
                "url": self.endpoint,
                "params": {"mode": "selected", "window": "24h", "by": "timeline", "limit": base_limit},
                "topic_hint": "",
                "direction_hint": "",
                "query": "",
                "boost": 0.0,
            }
        )
        # The system lanes feed the radar directly (hot weights, daily items),
        # so they go before the keyword lanes: whatever happens to the rest of
        # the plan, they sit inside the first hour's request budget.
        if self.source.get("daily_enabled", True):
            lanes.append(self._daily_lane)
        if self.source.get("hot_topics_enabled", True):
            lanes.append(self._hot_lane)
        query_limits = self.source.get("query_limits", {})
        for topic in self.config.topic_list():
            priority_name = str(topic.get("aihot_priority", "low"))
            limit = int(query_limits.get(priority_name, 0))
            if limit <= 0:
                continue
            boost = float(self.source.get("topic_boosts", {}).get(topic["id"], 1.0))
            queries: list[tuple[str, str]] = []
            for direction in topic.get("directions", []):
                for query in direction.get("aihot_queries", [])[:4]:
                    queries.append((direction["id"], query))
            for direction_id, query in queries:
                base_params = {
                    "mode": "all",
                    "window": self.source.get("window", "7d"),
                    "by": "timeline",
                    "limit": limit,
                    "q": query,
                }
                lanes.append(
                    {
                        "key": f"all:{topic['id']}:{direction_id}:{query}",
                        "lane": "all",
                        "url": self.endpoint,
                        "params": dict(base_params),
                        "topic_hint": topic["id"],
                        "direction_hint": direction_id,
                        "query": query,
                        "boost": 20.0 * boost,
                    }
                )
                # AI HOT public pool excludes arXiv unless paper is requested.
                if any(term in query.lower() for term in ("paper", "agent", "kv cache", "prefill", "code graph")):
                    paper_params = dict(base_params, category="paper", limit=min(limit, 30))
                    lanes.append(
                        {
                            "key": f"paper:{topic['id']}:{direction_id}:{query}",
                            "lane": "paper",
                            "url": self.endpoint,
                            "params": paper_params,
                            "topic_hint": topic["id"],
                            "direction_hint": direction_id,
                            "query": query,
                            "boost": 22.0 * boost,
                        }
                    )
        return lanes

    def _lane_plan_hash(self, lanes: list[dict[str, Any]]) -> str:
        plan = [
            {"key": lane["key"], "url": lane["url"], "params": lane["params"]}
            for lane in lanes
        ]
        return stable_hash(json.dumps(plan, ensure_ascii=False, sort_keys=True), length=32)

    # --------------------------------------------------------------- collect

    def collect(self) -> list[CollectedItem]:
        self._load_frozen()
        plan = self._planned_lanes()
        plan_hash = self._lane_plan_hash(plan)
        if self._frozen_lanes is not None:
            frozen = getattr(self, "_frozen_doc", {}) or {}
            if frozen.get("lane_plan_hash") != plan_hash:
                # A frozen run is immutable: refetching under a changed lane
                # plan would overwrite the freeze while INSERT OR IGNORE keeps
                # the old raw_items, splitting run state in two. Fail loudly
                # and require a fresh run instead.
                raise RuntimeError(
                    "AI Hot lane plan changed after this run was frozen "
                    f"(stored={frozen.get('lane_plan_hash')} current={plan_hash}); "
                    "create a new run for the new lane configuration"
                )

        items: list[CollectedItem] = []
        hot_entries: list[dict[str, Any]] = []
        lane_errors: dict[str, str] = {}
        succeeded_lanes: set[str] = set()
        for lane in plan:
            if self._quota_stop:
                # Every further request this hour would be refused, or would
                # trip the upstream block; fail the lane without sending.
                error = f"{self._quota_stop} (lane not attempted)"
                lane_errors[lane["key"]] = error
                self._lane_fetches[lane["key"]] = {
                    "url": lane["url"],
                    "retrieved_at": now_iso(),
                    "error": error,
                }
                continue
            try:
                payload = self._fetch_lane(lane)
                if self._lane_fetches.get(lane["key"], {}).get("error"):
                    lane_errors[lane["key"]] = str(self._lane_fetches[lane["key"]]["error"])
                    continue
                succeeded_lanes.add(lane["key"])
                if lane["lane"] == "hot":
                    hot_entries = self._collect_hot_lane(payload)
                elif lane["lane"] == "daily":
                    items.extend(self._collect_daily_lane(lane, payload))
                else:
                    items.extend(self._collect_items_lane(lane, payload))
            except (AIHotQuotaBlocked, AIHotQuotaExceeded) as exc:
                self._quota_stop = f"{type(exc).__name__}: {exc}"
                lane_errors[lane["key"]] = self._quota_stop
                self._lane_fetches[lane["key"]] = {
                    "url": lane["url"],
                    "retrieved_at": now_iso(),
                    "error": self._quota_stop,
                }
                LOGGER.warning("AI HOT stopping lane requests for this hour: %s", exc)
            except Exception as exc:
                lane_errors[lane["key"]] = f"{type(exc).__name__}: {exc}"
                self._lane_fetches[lane["key"]] = {
                    "url": lane["url"],
                    "retrieved_at": now_iso(),
                    "error": lane_errors[lane["key"]],
                }
                LOGGER.warning("AI HOT lane %s failed: %s", lane["key"], exc)

        if plan and not succeeded_lanes:
            raise RuntimeError(
                f"AI Hot provider failure: every planned lane failed ({'; '.join(sorted(lane_errors))})"
            )

        items = self._deduplicate(items)
        self._apply_hot_matches(items, hot_entries)
        # Freeze first, ledger second: a crash between the two leaves a
        # frozen run whose resume replays the same observations into the DB.
        # The reverse order could leave DB rows no freeze can explain.
        self._write_freeze(plan_hash)
        self._write_ledger()
        return items

    # ------------------------------------------------------------------ lanes

    def _collect_daily_lane(self, lane: dict[str, Any], payload: dict[str, Any]) -> list[CollectedItem]:
        report = payload.get("report") if isinstance(payload.get("report"), dict) else payload
        daily_date = str(report.get("date") or "")
        items: list[CollectedItem] = []
        for section in report.get("sections") or []:
            label = str(section.get("label") or section.get("title") or "").strip()
            for raw in section.get("items") or []:
                entry = enrich_daily_entry(raw, label, daily_date)
                self._record_upstream(entry, lane)
                # A daily entry needs a complete title/public-copy/original
                # triple before it may become a radar candidate; partial
                # entries stay internal-only observations.
                if not (str(entry.get("title") or "").strip() and _summary_variant(entry)):
                    continue
                links = entry.get("links") or {}
                original = links.get("original") or entry.get("url") or ""
                if not original:
                    continue
                item = self._item_from_raw(
                    entry,
                    lane=lane,
                    extra_payload={"aihot_daily_section": label, "aihot_daily_date": daily_date},
                )
                if item is not None:
                    items.append(item)
        return items

    def _collect_hot_lane(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for raw in payload.get("items") or payload.get("data") or []:
            self._record_upstream(raw, self._hot_lane)
            links = raw.get("links") or {}
            original = str(links.get("original") or raw.get("url") or "")
            entry = {
                "item_id": upstream_item_id(raw),
                "canonical_original": canonicalize_url(original),
                "story_id": upstream_story_id(raw),
                "rank": raw.get("rank"),
                "source_count": raw.get("sourceCount"),
                "signal_count": raw.get("signalCount"),
            }
            if entry["item_id"] or entry["canonical_original"]:
                entries.append(entry)
        return entries

    def _apply_hot_matches(self, items: list[CollectedItem], hot_entries: list[dict[str, Any]]) -> None:
        """Boost items already seen in other lanes; unmatched hot topics stay internal."""
        by_item_id: dict[str, CollectedItem] = {}
        by_canonical: dict[str, CollectedItem] = {}
        for item in items:
            if item.external_id:
                by_item_id.setdefault(item.external_id, item)
            if item.payload.get("aihot_canonical_original"):
                by_canonical.setdefault(item.payload["aihot_canonical_original"], item)
        for entry in hot_entries:
            target = by_item_id.get(entry["item_id"] or "") or by_canonical.get(entry["canonical_original"])
            if target is None:
                continue
            lanes = target.payload.setdefault("aihot_lanes", [target.payload.get("aihot_lane")])
            if "hot" not in lanes:
                lanes.append("hot")
            target.payload["aihot_hot_rank"] = entry["rank"]
            if entry["story_id"]:
                target.payload["aihot_story_id"] = target.payload.get("aihot_story_id") or entry["story_id"]

    # ------------------------------------------------------------------ fetch

    def _fetch_lane(self, lane: dict[str, Any]) -> dict[str, Any]:
        lane_key = lane["key"]
        url = lane["url"]
        params = lane["params"]
        if self._frozen_lanes is not None:
            frozen = self._frozen_lanes.get(lane_key)
            if frozen is not None:
                self._lane_fetches[lane_key] = dict(frozen, from_cache=True)
                return frozen.get("payload") or {}
            # A valid freeze must cover the whole planned lane set; a missing
            # lane is recorded as an error instead of silently going online.
            self._lane_fetches[lane_key] = {
                "url": url,
                "retrieved_at": now_iso(),
                "error": "missing_from_freeze",
            }
            return {}
        full_url = f"{url}?{urlencode(sorted(params.items()))}" if params else url
        state_key = f"aihot:{full_url}"
        state = self.db.get_source_state(state_key) or {}
        headers = {"If-None-Match": state["etag"]} if state.get("etag") else None
        response = self._live_get(url, params, headers)
        from_cache = False
        if response.status_code == 304:
            body = (state.get("payload") or {}).get("body")
            if body is None:
                # Legacy cache rows only stored the ETag. A 304 without a
                # cached body must never surface as "no content this run";
                # force a full fetch instead.
                LOGGER.warning("AI HOT 304 without cached body, refetching: %s", full_url)
                response = self._live_get(url, params, None)
                response.raise_for_status()
                payload = response.json()
            else:
                LOGGER.debug("AI HOT unchanged, replaying cached body: %s", full_url)
                payload = body
                from_cache = True
        else:
            response.raise_for_status()
            payload = response.json()
        etag = state.get("etag") if from_cache else response.headers.get("ETag")
        if not from_cache:
            self.db.upsert_source_state(
                state_key,
                etag=response.headers.get("ETag"),
                payload={"params": params, "body": payload},
            )
        self._lane_fetches[lane_key] = {
            "url": full_url,
            "etag": etag,
            "retrieved_at": now_iso(),
            "from_cache": from_cache,
            "payload": payload,
        }
        return payload

    # ------------------------------------------------------------- request budget

    def _live_get(self, url: str, params: dict[str, Any], headers: dict[str, str] | None):
        """One conditional lane request; every attempt is counted against the hourly budget."""
        response = self.http.get(
            url,
            params=params or None,
            headers=headers,
            before_request=self._before_live_request,
            no_retry_statuses=AIHOT_QUOTA_BLOCK_STATUSES,
        )
        if response.status_code in AIHOT_QUOTA_BLOCK_STATUSES:
            budget = self._ensure_budget()
            if budget is not None:
                budget.mark_blocked(3600.0)
            raise AIHotQuotaBlocked(
                f"upstream HTTP {response.status_code}: this address is over its hourly AI HOT quota "
                "and stays blocked for about an hour"
            )
        return response

    def _ensure_budget(self) -> _HourlyRequestBudget | None:
        if self._budget is not None:
            return self._budget
        if self._rate_limit["hourly_request_limit"] <= 0:
            # ``hourly_request_limit: 0`` disables the client-side mirror.
            return None
        payload = (self.db.get_source_state(AIHOT_REQUEST_LOG_KEY) or {}).get("payload") or {}
        self._budget = _HourlyRequestBudget(
            hourly_limit=self._rate_limit["hourly_request_limit"],
            reserve=self._rate_limit["hourly_reserve"],
            per_minute_limit=self._rate_limit["per_minute_limit"],
            max_wait_seconds=self._rate_limit["overflow_wait_minutes"] * 60.0,
            sent_at=list(payload.get("sent_at") or []),
            blocked_until=payload.get("blocked_until"),
            on_change=self._persist_request_log,
        )
        return self._budget

    def _persist_request_log(self) -> None:
        if self._budget is None:
            return
        self.db.upsert_source_state(
            AIHOT_REQUEST_LOG_KEY,
            payload={
                "schema": 1,
                "sent_at": self._budget.sent_at,
                "blocked_until": self._budget.blocked_until,
            },
        )

    def _before_live_request(self) -> None:
        budget = self._ensure_budget()
        if budget is not None:
            budget.acquire()

    @property
    def _daily_lane(self) -> dict[str, Any]:
        return {
            "key": "daily",
            "lane": "daily",
            "url": f"{self.api_base}/dailies/latest",
            "params": {},
            "topic_hint": "",
            "direction_hint": "",
            "query": "",
            "boost": 0.0,
        }

    def _collect_items_lane(self, lane: dict[str, Any], payload: dict[str, Any]) -> list[CollectedItem]:
        result: list[CollectedItem] = []
        for raw in payload.get("items") or payload.get("data") or []:
            self._record_upstream(raw, lane)
            item = self._item_from_raw(raw, lane=lane)
            if item is not None:
                if lane["boost"]:
                    item.priority += lane["boost"]
                result.append(item)
        return result

    def _item_from_raw(
        self,
        raw: dict[str, Any],
        *,
        lane: dict[str, Any],
        extra_payload: dict[str, Any] | None = None,
    ) -> CollectedItem | None:
        links = raw.get("links") or {}
        source = raw.get("source") or {}
        original = links.get("original") or raw.get("url") or ""
        aihot_url = links.get("aihot") or raw.get("permalink") or ""
        if not original and not aihot_url:
            return None
        variant = _summary_variant(raw)
        summary = variant["summary"] if variant else ""
        source_name = source.get("name") if isinstance(source, dict) else str(source or "AI HOT")
        payload: dict[str, Any] = {
            "aihot": raw,
            "upstream_source": source_name,
            "aihot_lane": lane["lane"],
            "aihot_lanes": [lane["lane"]],
            "aihot_canonical_original": canonicalize_url(original),
            # Every lane's copy candidate is kept (with its precise lane key)
            # so direct-copy can fall back to another lane's usable Chinese
            # summary and later prove exactly which frozen lane produced it.
            "aihot_copy_variants": [
                {
                    "lane": lane["lane"],
                    "lane_key": lane["key"],
                    "source_field": variant["source_field"],
                    "summary": summary,
                }
            ]
            if variant
            else [],
        }
        if raw.get("category") is not None:
            payload["aihot_category"] = raw.get("category")
        if raw.get("score") is not None:
            payload["aihot_score"] = raw.get("score")
        story_id = upstream_story_id(raw)
        if story_id:
            payload["aihot_story_id"] = story_id
        payload.update(extra_payload or {})
        return CollectedItem(
            source_id="aihot",
            discovery_source="AI HOT",
            source_level="B",
            discovery_only=True,
            title=raw.get("title") or raw.get("originalTitle") or "Untitled",
            summary=summary,
            original_url=original,
            aihot_url=aihot_url,
            published_at=raw.get("publishedAt") or raw.get("published_at"),
            discovered_at=raw.get("discoveredAt") or raw.get("discovered_at"),
            authors=raw.get("authors") or [],
            external_id=upstream_item_id(raw),
            topic_hint=lane["topic_hint"],
            direction_hint=lane["direction_hint"],
            priority=15.0,
            payload=payload,
        )

    # ------------------------------------------------------- freeze and ledger

    def _load_frozen(self) -> None:
        self._frozen_doc = {}
        if self.freeze_path is None or not self.freeze_path.exists():
            return
        frozen = read_json(self.freeze_path, {}) or {}
        if frozen.get("connector_version") != AIHOT_CONNECTOR_VERSION:
            LOGGER.warning("AI HOT freeze version mismatch (%s), refetching", frozen.get("connector_version"))
            return
        if frozen.get("run_id") != self.run_id:
            LOGGER.warning("AI HOT freeze belongs to another run, refetching")
            return
        self._frozen_doc = frozen
        self._frozen_lanes = frozen.get("lanes") or {}

    def _write_freeze(self, plan_hash: str) -> None:
        if self.freeze_path is None or self._frozen_lanes is not None:
            return
        write_json(
            self.freeze_path,
            {
                "connector_version": AIHOT_CONNECTOR_VERSION,
                "provider": AIHOT_PROVIDER,
                "run_id": self.run_id,
                "frozen_at": now_iso(),
                "lane_plan_hash": plan_hash,
                "ledger_error": getattr(self, "_ledger_error", None),
                "lanes": self._lane_fetches,
            },
        )

    @property
    def _hot_lane(self) -> dict[str, Any]:
        return {
            "key": "hot",
            "lane": "hot",
            "url": f"{self.api_base}/hot-topics",
            "params": {},
            "topic_hint": "",
            "direction_hint": "",
            "query": "",
            "boost": 0.0,
        }

    def _record_upstream(self, raw: dict[str, Any], lane: dict[str, Any]) -> None:
        """Append one internal ledger observation; never published anywhere."""
        if not self.run_id:
            return
        links = raw.get("links") or {}
        original = str(links.get("original") or raw.get("url") or "")
        aihot_url = str(links.get("aihot") or raw.get("permalink") or "")
        canonical = canonicalize_url(original)
        item_id = upstream_item_id(raw)
        title = str(raw.get("title") or raw.get("originalTitle") or "")
        summary = str(raw.get("summary") or raw.get("description") or "")
        if not (item_id or canonical or title):
            return
        record_id = stable_hash(
            self.run_id, "aihot-upstream", lane["key"], item_id or canonical or title
        )
        # The release gate compares the sidecar count with the unique records
        # the frozen input requires (last observation wins there), and the DB
        # upserts by record_id; a lane that delivers the same observation
        # twice must not inflate the count nor keep the stale first payload.
        fetched = self._lane_fetches.get(lane["key"]) or {}
        retrieved_at = now_iso()
        self._upstream_records[record_id] = {
                "record_id": record_id,
                "run_id": self.run_id,
                "provider": AIHOT_PROVIDER,
                "upstream_lane": lane["lane"],
                "lane_key": lane["key"],
                "lane_query": lane["query"] or None,
                "topic_hint": lane["topic_hint"] or None,
                "direction_hint": lane["direction_hint"] or None,
                "upstream_item_id": item_id or None,
                "upstream_story_id": upstream_story_id(raw) or None,
                "upstream_url": aihot_url or None,
                "original_url": original or None,
                "canonical_original_url": canonical or None,
                "published_at": raw.get("publishedAt") or raw.get("published_at"),
                "discovered_at": raw.get("discoveredAt") or raw.get("discovered_at"),
                "retrieved_at": retrieved_at,
                "retrieved_at_first": retrieved_at,
                "etag": fetched.get("etag"),
                "title": title or None,
                "summary": summary or None,
                "reason": str(raw.get("reason") or "") or None,
                "title_hash": f"sha256:{content_hash(title)}" if title else None,
                "summary_hash": f"sha256:{content_hash(summary)}" if summary else None,
                "raw_payload_json": json.dumps(raw, ensure_ascii=False),
                "selected_for_radar": 0,
                "radar_id": None,
                "decision_reason": None,
                "created_at": now_iso(),
            }

    def _write_ledger(self) -> None:
        """Persist the audit ledger and record the attempt in a status sidecar.

        The frozen responses are immutable, so the ledger status lives in its
        own sidecar that is rewritten on EVERY collect (fresh or replay):
        a resume that succeeds clears a previous error, and a resume that
        fails records it — the release gate reads the sidecar, not the
        freeze, so neither direction can silently diverge.
        """
        if not self.run_id:
            return
        error: str | None = None
        if self._upstream_records:
            try:
                self.db.upsert_radar_upstream_records(list(self._upstream_records.values()))
            except Exception as exc:  # noqa: BLE001
                # The audit ledger must never zero out successfully collected
                # public candidates: record the failure for the sidecar and
                # keep the collected items.
                error = f"{type(exc).__name__}: {exc}"
                self._ledger_error = error
                LOGGER.exception("AI HOT upstream ledger write failed (continuing with collected items)")
        self._write_ledger_status(error)

    def _write_ledger_status(self, error: str | None) -> None:
        if self.run_dir is None:
            return
        write_json_atomic(
            self.run_dir / "source-cache" / "aihot" / "ledger-status.json",
            {
                "schema": 1,
                "run_id": self.run_id,
                "updated_at": now_iso(),
                "records_attempted": len(self._upstream_records),
                "last_error": error,
            },
        )

    # ------------------------------------------------------------------ dedup

    @staticmethod
    def _merge_variants(target: dict[str, Any], other: dict[str, Any]) -> None:
        merged: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        for variant in [*(target.get("aihot_copy_variants") or []), *(other.get("aihot_copy_variants") or [])]:
            key = (
                str(variant.get("lane_key") or ""),
                str(variant.get("source_field") or ""),
                str(variant.get("summary") or ""),
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(variant)
        target["aihot_copy_variants"] = merged

    @staticmethod
    def _deduplicate(items: list[CollectedItem]) -> list[CollectedItem]:
        best: dict[str, CollectedItem] = {}
        for item in items:
            key = item.payload.get("aihot_canonical_original") or canonicalize_url(item.original_url) or item.external_id or item.title.lower()
            existing = best.get(key)
            if not existing or item.priority > existing.priority:
                if existing is not None:
                    AIHotCollector._merge_into(item, existing)
                best[key] = item
            else:
                AIHotCollector._merge_into(existing, item)
        return list(best.values())

    @staticmethod
    def _merge_into(target: CollectedItem, other: CollectedItem) -> None:
        target.payload["aihot_lanes"] = unique_preserve(
            [*(target.payload.get("aihot_lanes") or []), *(other.payload.get("aihot_lanes") or [])]
        )
        target.payload["aihot_story_id"] = target.payload.get("aihot_story_id") or other.payload.get("aihot_story_id")
        target.topic_hint = target.topic_hint or other.topic_hint
        target.direction_hint = target.direction_hint or other.direction_hint
        target.payload["matched_topics"] = unique_preserve(
            [*(target.payload.get("matched_topics") or []), other.topic_hint]
        )
        AIHotCollector._merge_variants(target.payload, other.payload)
        # If the weaker record carries a usable public copy and the stronger
        # one does not, keep the weaker copy as the reader-facing summary so a
        # boost-driven English winner cannot silently kill a Chinese summary.
        if not str(target.summary or "").strip() and str(other.summary or "").strip():
            target.summary = other.summary

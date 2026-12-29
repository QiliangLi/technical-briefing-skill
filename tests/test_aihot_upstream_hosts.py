"""The AI HOT upstream hosts (current aihot.news and retired aihot.virxact.com) stay invisible."""

from __future__ import annotations

import pytest

from briefing_skill.radar_direct import _public_url_error
from briefing_skill.utils import is_aihot_upstream_host


@pytest.mark.parametrize(
    "hostname",
    [
        "aihot.news",
        "AIHOT.NEWS",
        "aihot.news.",
        "www.aihot.news",
        "aihot.virxact.com",
        "api.aihot.virxact.com",
    ],
)
def test_upstream_hosts_and_subdomains_are_recognised(hostname: str) -> None:
    assert is_aihot_upstream_host(hostname) is True


@pytest.mark.parametrize("hostname", ["", None, "example.com", "notaihot.news", "aihot.news.example.com", "virxact.com"])
def test_other_hosts_are_not_upstream(hostname) -> None:
    assert is_aihot_upstream_host(hostname) is False


@pytest.mark.parametrize(
    "url",
    [
        "https://aihot.news/items/x",
        "https://www.aihot.news/items/x",
        "https://aihot.virxact.com/items/x",
    ],
)
def test_public_radar_url_rejects_every_upstream_host(url: str) -> None:
    assert _public_url_error(url) == "upstream discovery URL"

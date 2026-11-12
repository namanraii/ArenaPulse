"""Statistical (z-score) anomaly detection in CrowdSentinelAgent.

The current reading must be compared against the *previous* readings. Including
it in its own 5-sample baseline caps the z-score at (n - 1) / sqrt(n) ~= 1.79,
so the 2.5 threshold could never trigger a MEDIUM alert.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.agents.crowd_sentinel import CrowdSentinelAgent
from app.models import ZoneDensity

BASELINE = [0.30, 0.31, 0.29, 0.30, 0.31]


def _zone(density: float, trend: float = 0.0) -> ZoneDensity:
    return ZoneDensity(
        zone="Zone_7",
        density=density,
        capacity=1000,
        current_occupancy=int(density * 1000),
        trend=trend,
    )


@pytest.fixture
def sentinel() -> CrowdSentinelAgent:
    agent = CrowdSentinelAgent(llm_router=AsyncMock(), neo4j=AsyncMock())
    agent.log_action = AsyncMock()  # type: ignore[method-assign]
    return agent


@pytest.mark.asyncio
async def test_sudden_spike_raises_medium_alert(sentinel: CrowdSentinelAgent) -> None:
    for d in BASELINE:
        assert await sentinel.process_density_batch([_zone(d)]) == []

    alerts = await sentinel.process_density_batch([_zone(0.60)])

    assert len(alerts) == 1
    assert alerts[0].severity.value == "medium"
    assert alerts[0].zone == "Zone_7"


@pytest.mark.asyncio
async def test_normal_fluctuation_does_not_alert(sentinel: CrowdSentinelAgent) -> None:
    for d in BASELINE:
        await sentinel.process_density_batch([_zone(d)])

    assert await sentinel.process_density_batch([_zone(0.31)]) == []


@pytest.mark.asyncio
async def test_needs_five_prior_readings(sentinel: CrowdSentinelAgent) -> None:
    for d in BASELINE[:4]:
        await sentinel.process_density_batch([_zone(d)])

    # Only 4 prior readings: not enough history for a z-score yet.
    assert await sentinel.process_density_batch([_zone(0.60)]) == []


@pytest.mark.asyncio
async def test_history_records_current_reading(sentinel: CrowdSentinelAgent) -> None:
    for d in BASELINE:
        await sentinel.process_density_batch([_zone(d)])

    assert sentinel._history["Zone_7"] == BASELINE


def test_check_zone_uses_prior_history_only(sentinel: CrowdSentinelAgent) -> None:
    sentinel._history["Zone_7"] = list(BASELINE)
    alert = sentinel._check_zone(_zone(0.60))
    assert alert is not None
    assert alert.severity.value == "medium"

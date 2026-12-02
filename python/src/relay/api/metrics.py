"""Internal Prometheus endpoint for the Relay workspace."""

from fastapi import FastAPI, Response
from sqlalchemy import func, select

from relay.api.deps import SessionDep
from relay.config import get_settings
from relay.models import ProxyEndpoint, ScrapeJob
from relay.models.base import utcnow

app = FastAPI(openapi_url=None)


@app.get("/metrics")
async def metrics(session: SessionDep) -> Response:
    rows = await session.execute(select(ScrapeJob.status, func.count()).group_by(ScrapeJob.status))
    jobs = dict(rows.tuples().all())
    lines = ["# HELP relay_jobs Current number of stored jobs by state.", "# TYPE relay_jobs gauge"]
    for state in ("queued", "succeeded", "failed", "blocked"):
        lines.append(f'relay_jobs{{state="{state}"}} {jobs.get(state, 0)}')
    cutoff = utcnow() - get_settings().proxy_health_max_age
    count = await session.scalar(
        select(func.count())
        .select_from(ProxyEndpoint)
        .where(ProxyEndpoint.is_healthy.is_(True), ProxyEndpoint.checked_at >= cutoff)
    )
    lines.extend(
        [
            "# HELP relay_healthy_proxies Recently checked healthy upstreams.",
            "# TYPE relay_healthy_proxies gauge",
            f"relay_healthy_proxies {count}",
        ]
    )
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

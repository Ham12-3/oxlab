"""Queue scrapes, retrieve account-owned jobs and read credit balances."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from relay.api.deps import ApiKeyDep, SessionDep, SettingsDep
from relay.models import ScrapeJob
from relay.models.scrape_job import JobStatus
from relay.scraper.catalog import Book
from relay.scraper.fetch import BOOKS_URL
from relay.scraper.parsers import PARSERS, ParserName
from relay.services.credits import SCRAPE_COST, credit_balances
from relay.services.jobs import (
    InactiveAccountError,
    InsufficientCreditsError,
    JobOptionsConflict,
    submit_job,
)

router = APIRouter(prefix="/v1", tags=["scrape"])


class ScrapeRequest(BaseModel):
    render: bool = False
    parser: ParserName = "catalog"
    url: str = Field(max_length=255, examples=[BOOKS_URL])


class JobResponse(BaseModel):
    id: uuid.UUID
    url: str
    status: JobStatus
    created_at: datetime
    attempts: int
    parser: str
    render: bool
    books: list[Book] | None
    error: str | None
    credits_charged: int

    @classmethod
    def from_job(cls, job: ScrapeJob) -> "JobResponse":
        return cls(
            id=job.id,
            url=job.url,
            status=job.status,
            created_at=job.created_at,
            attempts=job.attempts,
            parser=job.parser,
            render=job.render,
            books=job.books,
            error=job.error,
            credits_charged=SCRAPE_COST if job.status == "succeeded" else 0,
        )


class CreditBalanceResponse(BaseModel):
    balance: int
    available: int


@router.post(
    "/scrape", status_code=202, responses={200: {"description": "Previously submitted job"}}
)
async def scrape(
    body: ScrapeRequest,
    response: Response,
    settings: SettingsDep,
    key: ApiKeyDep,
    session: SessionDep,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
) -> JobResponse:
    if body.url != BOOKS_URL:
        raise HTTPException(422, f"The supported scrape URL is {BOOKS_URL}")

    try:
        if body.parser == "copilot" and not settings.anthropic_api_key:
            raise HTTPException(503, "Copilot requires an Anthropic API key")
        job, created = await submit_job(
            session, key.account_id, idempotency_key, body.render, body.parser
        )
    except JobOptionsConflict:
        raise HTTPException(409, "Idempotency key already used with different options") from None
    except InsufficientCreditsError:
        raise HTTPException(402, "Insufficient scrape credits") from None
    except InactiveAccountError:
        raise HTTPException(403, "Account is inactive") from None

    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/v1/jobs/{job.id}"
    return JobResponse.from_job(job)


@router.get("/parsers")
async def list_parsers(key: ApiKeyDep, settings: SettingsDep) -> dict[str, bool]:
    return {name: name != "copilot" or bool(settings.anthropic_api_key) for name in PARSERS}


@router.get("/jobs")
async def list_jobs(
    key: ApiKeyDep, session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[JobResponse]:
    stmt = (
        select(ScrapeJob)
        .where(ScrapeJob.account_id == key.account_id)
        .order_by(ScrapeJob.created_at.desc(), ScrapeJob.id.desc())
        .limit(limit)
    )
    return [JobResponse.from_job(job) for job in await session.scalars(stmt)]


@router.get("/jobs/{job_id}")
async def get_job(job_id: uuid.UUID, key: ApiKeyDep, session: SessionDep) -> JobResponse:
    stmt = select(ScrapeJob).where(ScrapeJob.id == job_id, ScrapeJob.account_id == key.account_id)
    job = await session.scalar(stmt)
    if job is None:
        raise HTTPException(404, "Job not found")
    return JobResponse.from_job(job)


@router.get("/jobs/{job_id}/markdown", response_class=PlainTextResponse)
async def job_markdown(job_id: uuid.UUID, key: ApiKeyDep, session: SessionDep) -> Response:
    job = await get_job(job_id, key, session)
    if job.books is None:
        raise HTTPException(409, "Markdown is available for successful jobs")
    lines = ["# Relay bookstore", ""]
    for book in job.books:
        lines.append(f"- {book['title']} — {book['price']} {book['currency']}")
    return Response("\n".join(lines) + "\n", media_type="text/markdown")


@router.get("/credits")
async def get_credits(key: ApiKeyDep, session: SessionDep) -> CreditBalanceResponse:
    balance, available = await credit_balances(session, key.account_id)
    return CreditBalanceResponse(balance=balance, available=available)

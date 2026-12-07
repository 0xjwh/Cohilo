"""Worker-only callbacks; application credentials are never given to the model."""

import base64
import binascii
import hmac

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from research_workspace.agent_archives import MAX_ARCHIVE_BYTES
from research_workspace.api.common import Command
from .repository import BillingMode, public_job


class WorkerClaim(Command):
    worker_id: str = Field(min_length=1, max_length=200)
    billing_modes: list[BillingMode] = Field(default=['codex'], min_length=1, max_length=2)


class Attempt(Command):
    attempt_id: str = Field(min_length=1, max_length=64)
    attempt_token: str = Field(min_length=32, max_length=512, repr=False)


class Heartbeat(Attempt):
    progress: str | None = Field(default=None, min_length=1, max_length=1000)


class Result(Attempt):
    archive_base64: str = Field(max_length=((MAX_ARCHIVE_BYTES + 2) // 3) * 4, repr=False)


class Failure(Attempt):
    error: str = Field(min_length=1, max_length=2000)


def router(execution, runner_token):
    bearer = HTTPBearer(auto_error=False, scheme_name='workerBearer')

    def authorize(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not runner_token:
            raise HTTPException(503, 'Agent workers are not configured.')
        if credentials is None or not hmac.compare_digest(credentials.credentials, runner_token):
            raise HTTPException(401, 'A worker credential is required.')

    api = APIRouter(prefix='/internal/agent-jobs', tags=['Agent workers'], dependencies=[Depends(authorize)])

    @api.post('/claim')
    def claim(body: WorkerClaim) -> dict:
        return execution.claim(body.worker_id, billing_modes=body.billing_modes)

    @api.post('/{job_id}/heartbeat')
    def heartbeat(job_id: str, body: Heartbeat) -> dict:
        job = execution.jobs.heartbeat(job_id, body.attempt_id, body.attempt_token, body.progress)
        return {'job': public_job(job)}

    @api.post('/{job_id}/result')
    def result(job_id: str, body: Result) -> dict:
        try:
            raw = base64.b64decode(body.archive_base64, validate=True)
            if len(raw) > MAX_ARCHIVE_BYTES:
                raise ValueError('Result archive exceeds its size limit.')
            return execution.complete(job_id, body.attempt_id, body.attempt_token, raw)
        except (ValueError, binascii.Error) as error:
            raise HTTPException(422, str(error)) from error

    @api.post('/{job_id}/fail')
    def fail(job_id: str, body: Failure) -> dict:
        return {'job': public_job(execution.jobs.fail(job_id, body.attempt_id, body.attempt_token, body.error))}

    return api

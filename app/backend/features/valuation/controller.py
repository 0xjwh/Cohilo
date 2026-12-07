from typing import Literal

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse

from research_workspace.api.common import Command

from .domain import chat
from .domain.actions import chat_turn, dispatch_stage
from .domain.server import REPORT_POLICY
from research_workspace.jobs.repository import public_job


class Estimate(Command):
    ticker: str


class Record(Command):
    record: str


class Chat(Record):
    message: str
    use_agent: bool = False


class StageReview(Record):
    stage: str
    action: Literal["save", "approve", "rerun", "run"]
    revision: int
    comment: str = ""
    customization: dict | None = None
    selections: dict | None = None


class StageDispatch(Record):
    stage: str
    job: str


def artifact_response(path):
    headers = {"Content-Security-Policy": REPORT_POLICY} if path.suffix.lower() == ".html" else {}
    return FileResponse(path, headers=headers)


def router(workspace, *, execution=None):
    api = APIRouter(prefix="/valuation/api", tags=["Valuation Desk"])
    stages = workspace.stage_workflow()

    @api.get("/health")
    def health() -> dict:
        return {"application": "EvaluationTool", "workspace": workspace.identifier}

    @api.get("/workspace")
    def records() -> dict:
        return {"records": workspace.records(), "chatAvailable": chat.agent_available(),
                "dispatchAvailable": bool(execution and execution.enabled) or workspace.dispatch_available,
                "dispatchMode": "worker" if execution and execution.enabled else "conversation"}

    @api.get("/file", response_class=FileResponse)
    def attachment(record: str, path: str):
        return artifact_response(workspace.attachment(record, path))

    @api.get("/stages")
    def workflow(record: str) -> dict:
        return execution.snapshot(record) if execution else stages.snapshot(record)

    @api.get("/stages/artifact", response_class=FileResponse)
    def artifact(record: str, stage: str, direction: str, document: str | None = None):
        return artifact_response(stages.artifact(record, stage, direction, document))

    @api.get("/chat")
    def messages(record: str) -> dict:
        return {"messages": workspace.messages(workspace.get(record)["id"]), "chatAvailable": chat.agent_available()}

    @api.post("/requests", status_code=201)
    def create(body: Estimate) -> dict:
        return {"record": workspace.create(body.ticker)}

    @api.post("/dispatch")
    def dispatch(body: Record) -> dict:
        record, message = workspace.dispatch(body.record)
        return {"record": record, "message": message}

    @api.post("/stages")
    def review(body: StageReview) -> dict:
        workflow = execution if execution else stages
        return workflow.update(body.record, body.stage, body.action, body.revision, body.comment,
                             body.customization, body.selections)

    @api.post("/stages/dispatch", responses={202: {"description": "Durable stage job accepted."}})
    def send_stage(body: StageDispatch, response: Response) -> dict:
        if execution and execution.enabled:
            result = execution.dispatch(body.record, body.stage, body.job)
            response.status_code = 202
            return result
        if execution:
            result = execution.legacy_dispatch(body.record, body.stage, body.job)
            if 'job' in result:
                response.status_code = 202
            return result
        return dispatch_stage(workspace, stages, body.record, body.stage, body.job)

    @api.get("/jobs/{job_id}")
    def job_status(job_id: str) -> dict:
        if execution is None:
            raise KeyError("Background jobs are unavailable.")
        return {"job": public_job(execution.jobs.get(job_id))}

    @api.get("/jobs/{job_id}/result")
    def job_result(job_id: str) -> dict:
        if execution is None:
            raise KeyError("Background jobs are unavailable.")
        result = execution.jobs.get_result(job_id)
        return {key: result[key] for key in ("service_input", "service_output", "artifact_hashes")}

    @api.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, body: Command) -> dict:
        if execution is None:
            raise KeyError("Background jobs are unavailable.")
        return execution.control(job_id, "cancel")

    @api.post("/jobs/{job_id}/retry", status_code=202)
    def retry_job(job_id: str, body: Command) -> dict:
        if execution is None or not execution.enabled:
            raise ValueError("Configure the worker before retrying a job.")
        return execution.control(job_id, "retry")

    @api.post("/chat")
    def ask(body: Chat) -> dict:
        return chat_turn(workspace, body.record, body.message, body.use_agent, chat.agent_available())

    return api

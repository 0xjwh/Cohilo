"""Browser API for choosing the billing mode of newly queued background agent jobs."""

from fastapi import APIRouter
from pydantic import Field

from research_workspace.api.common import Command


class AgentExecutionPreferences(Command):
    use_api: bool
    revision: int = Field(ge=0)


class UpdateAgentExecutionPreferences(Command):
    use_api: bool
    expected_revision: int = Field(ge=0)


def router(repository):
    api = APIRouter(prefix="/api/settings", tags=["Workspace settings"])

    @api.get("/agent-execution", response_model=AgentExecutionPreferences)
    def get_agent_execution_preferences():
        return repository.execution_preferences()

    @api.put("/agent-execution", response_model=AgentExecutionPreferences,
             responses={409: {"description": "Another session changed the execution preference."}})
    def update_agent_execution_preferences(body: UpdateAgentExecutionPreferences):
        return repository.set_execution_preferences(body.use_api, body.expected_revision)

    return api

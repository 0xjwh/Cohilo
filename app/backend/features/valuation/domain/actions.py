"""Application actions shared by the desktop and FastAPI controllers."""

from . import chat
from .workspace import Conflict


def dispatch_stage(workspace, stages, record, stage, job, *, before_claim=None):
    if not workspace.dispatch_available:
        raise Conflict("Link a Codex project conversation, or copy the saved stage prompt into your chat.")
    prepared = (stages.claim_dispatch(record, stage, job, before_claim=before_claim) if before_claim is not None
                else stages.claim_dispatch(record, stage, job))
    try:
        delivery = workspace.send_to_codex(prepared["prompt"])
    except Exception:
        stages.finish_dispatch(record, stage, job, "uncertain")
        raise
    workflow = stages.finish_dispatch(
        record, stage, job, delivery["status"],
    )
    return {"workflow": workflow, "message": delivery["message"]}


def chat_turn(workspace, record_id, message, use_agent, chat_available):
    if not isinstance(message, str) or not 0 < len(message.strip()) <= 4000:
        raise ValueError("Enter a message between 1 and 4,000 characters.")
    if not isinstance(use_agent, bool):
        raise ValueError("Choose a valid chat mode.")
    records = workspace.records()
    record = workspace.get(record_id, records)
    if use_agent and not chat_available:
        raise Conflict("Codex chat is unavailable. Choose the local research assistant.")
    before = workspace.messages(record["id"])
    reply = chat.answer(record, records, message.strip(), before, use_agent=use_agent)
    workspace.save_turn(record["id"], len(before), message.strip(), reply)
    return {"messages": workspace.messages(record["id"]), "chatAvailable": chat_available}

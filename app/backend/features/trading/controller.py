from fastapi import APIRouter

from research_workspace.api.common import Command

from .domain.coaching import agent_available, agent_review


class TradeInput(Command):
    trade: dict
    revision: int | None = None


class RulesInput(Command):
    rules: dict
    revision: int


class Preview(Command):
    trade: dict
    mode: str | None = None


class Analysis(Command):
    id: str
    mode: str | None = None


class AgentReview(Analysis):
    consent: bool


class Window(Command):
    id: str
    before_days: int | None = None
    after_days: int | None = None


def router(store):
    api = APIRouter(prefix="/trading/api", tags=["Trading Coach"])

    @api.get("/state")
    @api.head("/state", include_in_schema=False)
    def state() -> dict:
        return {**store.state(), "agent_available": agent_available()}

    @api.post("/trades")
    def save_trade(body: TradeInput) -> dict:
        return {"trade": store.save_trade(body.trade, body.revision)}

    @api.post("/rules")
    def save_rules(body: RulesInput) -> dict:
        return {"rules": store.save_rules(body.rules, body.revision)}

    @api.post("/preview")
    def preview(body: Preview) -> dict:
        trade = store.preview(body.trade, body.mode)
        return {"trade": trade, "analysis": trade["analysis"]}

    @api.post("/analyze")
    def analyze(body: Analysis) -> dict:
        trade = store.save_analysis(body.id, mode=body.mode)
        return {"trade": trade, "analysis": trade["analysis"]}

    @api.post("/agent-review")
    def request_review(body: AgentReview) -> dict:
        if not body.consent:
            raise ValueError("Confirm sending the selected trade and rules before requesting a review.")
        trade, rules = store.get(body.id)
        review = agent_review(trade, rules, body.mode)
        updated = store.save_analysis(body.id, review=review)
        return {"trade": updated, "review": {k: v for k, v in review.items() if k != "evidence"}}

    def chart(window, refresh):
        trade, rules = store.get(window.id)
        default = rules["chart_context_days"]
        return store.get_chart(trade, default if window.before_days is None else window.before_days,
                               default if window.after_days is None else window.after_days, refresh=refresh)

    @api.get("/chart")
    @api.head("/chart", include_in_schema=False)
    def cached_chart(id: str, before_days: int | None = None, after_days: int | None = None) -> dict:
        return chart(Window(id=id, before_days=before_days, after_days=after_days), False)

    @api.post("/chart", include_in_schema=False)
    @api.post("/chart/refresh")
    def refresh_chart(body: Window) -> dict:
        return chart(body, True)

    return api

from pydantic import BaseModel, ConfigDict


class Command(BaseModel):
    """Reject unknown fields and implicit type conversions on incoming commands."""

    model_config = ConfigDict(extra="forbid", strict=True)

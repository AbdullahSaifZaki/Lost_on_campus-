"""Validated, injectable limits for a single report workflow."""

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat


class WorkflowSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    attempt_timeout: PositiveFloat = 6
    local_timeout: PositiveFloat = 1
    image_timeout: PositiveFloat = 2
    max_attempts: int = Field(default=2, ge=1, le=5)
    retry_delay: float = Field(default=0.25, ge=0)
    failure_threshold: int = Field(default=3, ge=1)
    cooldown: PositiveFloat = 30
    recursion_limit: int = Field(default=8, ge=5)
    max_output_tokens: int = Field(default=512, ge=1)

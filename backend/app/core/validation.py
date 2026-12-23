"""Validate a partial update by validating the merged result with the create schema."""

from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.errors import Invalid


def validate_merged[M: BaseModel](
    model: type[M], current: dict[str, Any], patch: dict[str, Any]
) -> M:
    try:
        return model.model_validate(current | patch)
    except ValidationError as exc:
        messages = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'body'}: {e['msg']}" for e in exc.errors()
        )
        raise Invalid(messages) from exc

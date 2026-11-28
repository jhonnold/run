from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, TypeAdapter


class ValidationIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ValidationErrorResponse(BaseModel):
    detail: list[ValidationIssue]


_ISSUES = TypeAdapter(list[ValidationIssue])


async def validation_error_without_input(request: Request, error: Exception) -> JSONResponse:
    """Answer a 422 without the input that FastAPI echoes by default, which can hold a key."""
    del request
    issues = error.errors() if isinstance(error, RequestValidationError) else ()
    body = ValidationErrorResponse(detail=_ISSUES.validate_python(issues))
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=body.model_dump()
    )

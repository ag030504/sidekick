"""The API error type every route raises, turned into the contract's JSON error body."""

from app.models import ErrorBody


class ApiError(Exception):
    """An error the frontend can show: a contract error code, a message and an HTTP status."""

    def __init__(self, status_code: int, body: ErrorBody) -> None:
        super().__init__(body.message)
        self.status_code = status_code
        self.body = body

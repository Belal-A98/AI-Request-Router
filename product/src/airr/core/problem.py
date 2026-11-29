"""Transport-independent error value; rendered as HTTP by the API adapter."""


class APIProblem(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        headers: dict | None = None,
        details: list[dict] | None = None,
    ):
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}
        self.details = details or []

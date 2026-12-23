"""Domain errors raised by services and translated to HTTP in one place."""


class AppError(Exception):
    status_code = 400
    detail = "Request could not be processed"

    def __init__(self, detail: str | None = None, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail or self.detail)
        self.detail = detail or self.detail
        self.headers = headers


class NotAuthenticated(AppError):
    status_code = 401
    detail = "Not authenticated"


class InvalidCredentials(AppError):
    status_code = 401
    detail = "Invalid email or password"


class Forbidden(AppError):
    status_code = 403
    detail = "You do not have permission to do this"


class NotFound(AppError):
    status_code = 404
    detail = "Not found"


class Conflict(AppError):
    status_code = 409
    detail = "Conflict"


class Invalid(AppError):
    status_code = 422
    detail = "Invalid input"


class TooLarge(AppError):
    status_code = 413
    detail = "Request body is too large"


class RateLimited(AppError):
    status_code = 429
    detail = "Too many attempts. Try again later."


class ServiceUnavailable(AppError):
    status_code = 503
    detail = "Temporarily unavailable"

"""Errors that are sent to the page as JSON."""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, fields: dict[str, str] | None = None, **extra):
        super().__init__(code)
        self.status = status
        self.body = {"error": code, "message": message, "fields": fields or {}, **extra}

    @property
    def code(self) -> str:
        return self.body["error"]


def invalid(fields: dict[str, str] | None = None, message: str | None = None) -> ApiError:
    return ApiError(422, "validation", message or next(iter((fields or {}).values()), "The request is not valid."), fields)


def not_found(message: str = "This upload is not known.") -> ApiError:
    return ApiError(404, "not_found", message)


def unavailable() -> ApiError:
    return ApiError(503, "unavailable", "The station's server cannot be reached. Please try again later.")


def invalid_key() -> ApiError:
    return ApiError(401, "invalid_key", "This link is no longer valid.")


def limit_reached(message: str) -> ApiError:
    return ApiError(429, "limit_reached", message)


def wrong_offset(size: int) -> ApiError:
    return ApiError(409, "offset", "The upload continues at another position.", size=size)


def too_large(message: str) -> ApiError:
    return ApiError(413, "too_large", message)

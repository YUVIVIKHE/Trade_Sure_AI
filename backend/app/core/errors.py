class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def not_found(what: str) -> AppError:
    return AppError(404, "NOT_FOUND", f"{what} not found")


def conflict(message: str, code: str = "CONFLICT", details=None) -> AppError:
    return AppError(409, code, message, details)


def invalid(message: str, details=None) -> AppError:
    return AppError(422, "VALIDATION_ERROR", message, details)


def forbidden(message: str = "You do not have permission to do this") -> AppError:
    return AppError(403, "FORBIDDEN", message)

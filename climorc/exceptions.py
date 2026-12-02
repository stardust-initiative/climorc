"""Custom exceptions for climorc."""


class ClimorcError(Exception):
    """Raised when a climorc operation fails."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message

class SessionExpiredError(Exception):
    pass


class BrowserDisconnectedError(RuntimeError):
    """Raised when the Playwright page, browser, or driver connection is gone."""


class LotNotAvailableError(Exception):
    pass


class BotDetectedError(Exception):
    pass


class ImageEndpointUnavailableError(Exception):
    """Image/video metadata is temporarily unavailable; lot details may continue."""

    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = max(0, int(retry_after or 0))


class DynamicEndpointUnavailableError(Exception):
    """Live bid data is temporarily unavailable; embedded bid data may be used."""

    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = max(0, int(retry_after or 0))

class PaperCoinError(Exception):
    code = "PAPERCOIN_ERROR"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class AccountNotFoundError(PaperCoinError):
    code = "ACCOUNT_NOT_FOUND"


class AccountDeletedError(PaperCoinError):
    code = "ACCOUNT_DELETED"


class InsufficientCashError(PaperCoinError):
    code = "INSUFFICIENT_CASH"


class InsufficientPositionError(PaperCoinError):
    code = "INSUFFICIENT_POSITION"


class MarketResolutionError(PaperCoinError):
    code = "MARKET_NOT_RESOLVED"


class AmbiguousMarketError(PaperCoinError):
    code = "AMBIGUOUS_MARKET"

    def __init__(self, message: str, candidates: list[dict]):
        super().__init__(message)
        self.candidates = candidates


class QuoteUnavailableError(PaperCoinError):
    code = "QUOTE_UNAVAILABLE"


class ExternalAPIError(PaperCoinError):
    code = "EXTERNAL_API_ERROR"

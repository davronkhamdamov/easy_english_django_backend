class AIEngineError(Exception):
    """Base exception for AI Engine communication errors."""
    pass


class AIEngineUnavailable(AIEngineError):
    """Raised when the AI Engine service is unreachable or network times out."""
    pass


class AIEngineTimeout(AIEngineError):
    """Raised when an AI Engine request exceeds its configured timeout threshold."""
    pass


class AIEngineAuthenticationError(AIEngineError):
    """Raised when service-to-service authentication with AI Engine fails."""
    pass


class AIEngineInvalidResponse(AIEngineError):
    """Raised when the AI Engine returns malformed or non-schema-compliant output."""
    pass


class AIEngineRateLimited(AIEngineError):
    """Raised when the AI Engine or upstream provider rate-limits requests."""
    pass

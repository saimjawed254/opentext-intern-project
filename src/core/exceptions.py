"""Custom exceptions for the AI-Powered Cloud Cost Optimizer."""


class CostOptimizerError(Exception):
    """Base exception for all application errors."""


class ConfigurationError(CostOptimizerError):
    """Raised when required environment variables or settings are invalid."""


class LLMRequestError(CostOptimizerError):
    """Raised when an HTTP/API request to the LLM provider fails."""


class LLMResponseError(CostOptimizerError):
    """Raised when the LLM returns non-JSON or schema-invalid output."""


class ProfileExtractionError(CostOptimizerError):
    """Raised when project profile extraction cannot proceed or save."""


class BillingGenerationError(CostOptimizerError):
    """Raised when synthetic billing generation cannot proceed or save."""


class CostAnalysisError(CostOptimizerError):
    """Raised when cost analysis or recommendation generation cannot proceed."""

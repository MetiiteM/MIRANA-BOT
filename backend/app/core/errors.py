class AppError(Exception):
    """Application error with a message suitable for local operators."""


class ConfigurationError(AppError):
    """Required runtime configuration is missing or invalid."""

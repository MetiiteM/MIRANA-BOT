class AppError(Exception):
    """Application error with a message suitable for local operators."""


class ConfigurationError(AppError):
    """Required runtime configuration is missing or invalid."""


class InvalidOperation(AppError):
    """Input violates a service invariant."""


class IdempotencyConflict(AppError):
    """A key was already used for a different operation."""


class NotFound(AppError):
    """The requested entity does not exist."""


class InsufficientFunds(AppError):
    """An operation would overdraw the wallet."""


class SecretDecryptionError(AppError):
    """Stored ciphertext could not be authenticated or decoded."""


class CommerceError(AppError):
    """The requested purchase, trial or service action cannot be applied."""


class TrialCooldown(CommerceError):
    """A user has a recent or pending trial."""

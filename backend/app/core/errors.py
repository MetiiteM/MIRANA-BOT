class AppError(Exception):
    """Application error with a message suitable for local operators."""


class ConfigurationError(AppError):
    """Required runtime configuration is missing or invalid."""


class InvalidOperation(AppError):
    """Input violates a service invariant."""


class InvalidPaymentOffsets(InvalidOperation):
    """The configured minimum exceeds the maximum payment offset."""


class IdempotencyConflict(AppError):
    """A key was already used for a different operation."""


class NotFound(AppError):
    """The requested entity does not exist."""


class InsufficientFunds(AppError):
    """An operation would overdraw the wallet."""


class SecretDecryptionError(AppError):
    """Stored ciphertext could not be authenticated or decoded."""


class ConfigNameTaken(InvalidOperation):
    """The requested final client name is reserved on the selected panel."""


class CommerceError(AppError):
    """The requested purchase, trial or service action cannot be applied."""


class TrialCooldown(CommerceError):
    """A user has a recent or pending trial."""


class PaymentError(AppError):
    """A checkout or payment transition could not be applied."""


class WalletQuoteChanged(PaymentError):
    """The order amount has changed since the wallet preview."""


class ReceiptError(PaymentError):
    """The receipt upload is invalid or cannot be accepted."""


class AuthorizationError(AppError):
    """The current identity cannot perform the requested action."""

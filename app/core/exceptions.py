class ApplicationError(Exception):
    """Base domain exception."""


class CustomerNotFoundError(ApplicationError):
    pass


class ModelNotReadyError(ApplicationError):
    pass


class DataValidationError(ApplicationError):
    pass


class AgentProviderError(ApplicationError):
    pass


class AuthenticationError(ApplicationError):
    """The caller is not signed in, or the credentials are wrong."""


class PermissionDeniedError(ApplicationError):
    """The caller is signed in but their role does not allow the action."""


class RecordNotFoundError(ApplicationError):
    pass


class ConflictError(ApplicationError):
    """The request collides with an existing record."""

class ApplicationError(Exception):
    """Base domain exception."""


class CustomerNotFoundError(ApplicationError):
    pass


class DataValidationError(ApplicationError):
    pass

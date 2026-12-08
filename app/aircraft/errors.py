class RepositoryError(Exception):
    """An unexpected persistence failure."""


class AircraftAlreadyExists(Exception):
    """The aircraft's tail number is already registered."""


class AircraftNotFound(Exception):
    """No aircraft has this tail number."""

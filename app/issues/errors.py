class IssueNotFound(Exception):
    """No issue matches the requested aircraft and UUID."""


class IssueStateConflict(Exception):
    """The requested transition is invalid for the current issue state."""

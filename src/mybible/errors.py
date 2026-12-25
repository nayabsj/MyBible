"""Application-specific exceptions."""


class MyBibleError(Exception):
    """Base exception for expected application errors."""


class DatabaseMigrationError(MyBibleError):
    """Raised when the local database cannot be migrated safely."""


class BibleImportValidationError(MyBibleError):
    """Raised when a user-provided Bible archive is not safe to import in full."""


class QTSourceChangedError(MyBibleError):
    """Raised when saving would overwrite Markdown changed outside the editor."""


class BackupError(MyBibleError):
    """Raised when a backup cannot be created or safely restored."""

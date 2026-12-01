import logging
from pathlib import Path

import firebase_admin
from firebase_admin import credentials

from app.config import settings

logger = logging.getLogger(__name__)


def is_firebase_initialized() -> bool:
    try:
        firebase_admin.get_app()
        return True
    except ValueError:
        return False


def initialize_firebase() -> firebase_admin.App | None:
    """Initialize Firebase Admin once and return the default app if configured."""
    try:
        return firebase_admin.get_app()
    except ValueError:
        credential_path = Path(settings.FIREBASE_CREDENTIALS_PATH).expanduser()
        if not credential_path.is_absolute():
            credential_path = Path.cwd() / credential_path

        if not credential_path.is_file():
            message = (
                "Firebase service-account file was not found at "
                f"{credential_path}. Configure FIREBASE_CREDENTIALS_PATH."
            )
            if settings.FCM_REQUIRED_ON_STARTUP:
                raise FileNotFoundError(message)
            logger.warning("%s Push notifications are disabled.", message)
            return None

        credential = credentials.Certificate(str(credential_path))
        return firebase_admin.initialize_app(credential)


def shutdown_firebase(app: firebase_admin.App | None) -> None:
    """Release the Firebase app during application shutdown."""
    if app is not None:
        try:
            firebase_admin.delete_app(app)
        except ValueError:
            pass

"""Connection to MongoDB, with a clear error if the database is not running."""
import logging

from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError

from src.config import DB_NAME, MONGO_URI

log = logging.getLogger(__name__)


class DatabaseUnavailableError(RuntimeError):
    """Raised when MongoDB cannot be reached."""


def get_db(uri: str = MONGO_URI, db_name: str = DB_NAME):
    """Connect to MongoDB and return the database. Stops with a clear message if it is down."""
    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    try:
        client.admin.command("ping")  # MongoClient connects lazily, so test it now
    except ServerSelectionTimeoutError as err:
        raise DatabaseUnavailableError(
            f"Cannot reach MongoDB at {uri}. Is the Docker container running? "
            "Try: docker compose up -d"
        ) from err
    log.info("Connected to MongoDB database '%s'", db_name)
    return client[db_name]

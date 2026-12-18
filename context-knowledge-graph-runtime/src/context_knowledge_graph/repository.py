import hashlib
import json
from datetime import UTC, datetime

from bson import json_util
from pymongo import MongoClient


def plain(value):
    """Stable JSON-safe representation used for source provenance and HTTP responses."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or UTC).isoformat()
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return json.loads(json_util.dumps(value))


def digest(value):
    return hashlib.sha256(json.dumps(plain(value), sort_keys=True).encode()).hexdigest()


class Repository:
    """One Atlas client per API process. The Studio only reads; fixture scripts own writes."""

    def __init__(self, settings, database=None):
        self.settings = settings
        self.client = None
        if database is not None:
            self.db = database
        else:
            if not settings.mongo_uri:
                raise RuntimeError("Set CONTEXT_KNOWLEDGE_GRAPH_MONGODB_URI in the local .env")
            # Fail connection selection within 10s so UI runs can return a useful failure.
            self.client = MongoClient(
                settings.mongo_uri,
                appname="context-knowledge-graph-portable-runtime",
                serverSelectionTimeoutMS=10000,
                tz_aware=True,
            )
            self.db = self.client[settings.database]

    def close(self):
        if self.client is not None:
            self.client.close()

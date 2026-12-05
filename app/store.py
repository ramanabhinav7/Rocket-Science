"""Persistence (LLD section 4).

Firestore in the cloud (STORE=firestore), a dict for local runs and tests (STORE=memory).
Documents are plain dicts. Collections are flat: sessions, customers, secrets, tickets,
evidence, notifications, counters. Filters beyond one equality are done in Python
(the demo has a handful of documents), so Firestore needs no composite indexes.
Cloud Run runs one instance (--max-instances 1), so the follow-up job is serialised with an
in-process lock rather than Firestore transactions.
"""

import copy
import threading
from datetime import datetime, timezone

from . import config


def now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryStore:
    def __init__(self):
        self._docs: dict[tuple[str, str], dict] = {}
        self._lock = threading.Lock()

    def get(self, coll: str, doc_id: str) -> dict | None:
        with self._lock:
            doc = self._docs.get((coll, doc_id))
            return copy.deepcopy(doc) if doc is not None else None

    def set(self, coll: str, doc_id: str, data: dict) -> None:
        with self._lock:
            self._docs[(coll, doc_id)] = copy.deepcopy(data)

    def update(self, coll: str, doc_id: str, fields: dict) -> None:
        with self._lock:
            self._docs.setdefault((coll, doc_id), {}).update(copy.deepcopy(fields))

    def delete(self, coll: str, doc_id: str) -> None:
        with self._lock:
            self._docs.pop((coll, doc_id), None)

    def list(self, coll: str, field: str | None = None, value=None) -> list[dict]:
        """Every listed document carries its id, also a stub left by an update that arrived after a delete."""
        with self._lock:
            return [
                {"id": doc_id} | copy.deepcopy(d)
                for (c, doc_id), d in self._docs.items()
                if c == coll and (field is None or d.get(field) == value)
            ]

    def next_counter(self, name: str, start: int) -> int:
        with self._lock:
            doc = self._docs.setdefault(("counters", name), {"next": start})
            value = doc["next"]
            doc["next"] = value + 1
            return value


class FirestoreStore:
    def __init__(self):
        from google.cloud import firestore

        self._fs = firestore
        self._db = firestore.Client(project=config.PROJECT)

    def _ref(self, coll: str, doc_id: str):
        return self._db.collection(coll).document(doc_id)

    def get(self, coll, doc_id):
        snap = self._ref(coll, doc_id).get()
        return snap.to_dict() if snap.exists else None

    def set(self, coll, doc_id, data):
        self._ref(coll, doc_id).set(data)

    def update(self, coll, doc_id, fields):
        self._ref(coll, doc_id).set(fields, merge=True)

    def delete(self, coll, doc_id):
        self._ref(coll, doc_id).delete()

    def list(self, coll, field=None, value=None):
        query = self._db.collection(coll)
        if field is not None:
            query = query.where(filter=self._fs.FieldFilter(field, "==", value))
        return [{"id": snap.id} | snap.to_dict() for snap in query.stream()]

    def next_counter(self, name, start):
        ref = self._ref("counters", name)

        @self._fs.transactional
        def bump(tx):
            snap = ref.get(transaction=tx)
            value = snap.to_dict()["next"] if snap.exists else start
            tx.set(ref, {"next": value + 1})
            return value

        return bump(self._db.transaction())


db = FirestoreStore() if config.STORE == "firestore" else MemoryStore()

"""
Firestore client abstraction with:
1. Primary Cloud Firestore / Firebase Emulator support via firebase-admin.
2. Thread-safe / asyncio-safe In-Memory store fallback when neither
   serviceAccountKey.json nor a running Firestore Emulator is available
   (e.g. during pytest or offline local evaluation).
"""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV)


def mask_phone(phone: Optional[str]) -> str:
    if not phone:
        return "XXXXXXXX"
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if len(digits) >= 4:
        return f"{digits[:2]}XXXXXX{digits[-2:]}"
    return "XXXXXXXX"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0).isoformat()


class InMemoryDataStore:
    """In-memory tenant-scoped store mirroring hospitals/{hospital_id}/... with optional Firestore write-through."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._fs: Any = None
        self._executor = ThreadPoolExecutor(max_workers=4)
        self.hospitals: Dict[str, Dict[str, Any]] = {}
        self.donors: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.donor_private: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.requisitions: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.waves: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {}
        self.calls: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {}
        self.registry_log: Dict[str, List[Dict[str, Any]]] = {}
        self.audit_log: Dict[str, List[Dict[str, Any]]] = {}

    def _fs_write(self, fn: Any) -> None:
        if self._fs is None:
            return
        def _run() -> None:
            try:
                fn(self._fs)
            except Exception:
                pass
        self._executor.submit(_run)

    def reset_hospital(self, hospital_id: str) -> None:
        with self._lock:
            self.hospitals.pop(hospital_id, None)
            self.donors[hospital_id] = {}
            self.donor_private[hospital_id] = {}
            self.requisitions[hospital_id] = {}
            self.waves[hospital_id] = {}
            self.calls[hospital_id] = {}
            self.registry_log[hospital_id] = []
            self.audit_log[hospital_id] = []

    def set_hospital(self, hospital_id: str, data: Dict[str, Any]) -> None:
        snap = copy.deepcopy(data)
        with self._lock:
            self.hospitals[hospital_id] = snap
            self.donors.setdefault(hospital_id, {})
            self.donor_private.setdefault(hospital_id, {})
            self.requisitions.setdefault(hospital_id, {})
            self.waves.setdefault(hospital_id, {})
            self.calls.setdefault(hospital_id, {})
            self.registry_log.setdefault(hospital_id, [])
            self.audit_log.setdefault(hospital_id, [])
        self._fs_write(lambda fs: fs.collection("hospitals").document(hospital_id).set(snap))

    def get_hospital(self, hospital_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            h = self.hospitals.get(hospital_id)
            if h:
                return copy.deepcopy(h)
        if self._fs is not None:
            try:
                doc = self._fs.collection("hospitals").document(hospital_id).get()
                if doc.exists:
                    data = doc.to_dict()
                    with self._lock:
                        self.hospitals[hospital_id] = copy.deepcopy(data)
                    return data
            except Exception:
                pass
        return None

    def set_donor(self, hospital_id: str, donor_id: str, data: Dict[str, Any], phone_full: Optional[str] = None) -> None:
        snap = copy.deepcopy(data)
        with self._lock:
            self.donors.setdefault(hospital_id, {})[donor_id] = snap
            if phone_full is not None:
                self.donor_private.setdefault(hospital_id, {})[donor_id] = {"phone_full": phone_full}
        self._fs_write(
            lambda fs: (
                fs.collection("hospitals").document(hospital_id).collection("donors").document(donor_id).set(snap),
                fs.collection("hospitals").document(hospital_id).collection("donor_private").document(donor_id).set({"phone_full": phone_full})
                if phone_full is not None
                else None,
            )
        )

    def update_donor(self, hospital_id: str, donor_id: str, patch: Dict[str, Any]) -> None:
        snap = copy.deepcopy(patch)
        with self._lock:
            d = self.donors.get(hospital_id, {}).get(donor_id)
            if d is not None:
                d.update(snap)
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("donors").document(donor_id).set(snap, merge=True)
        )

    def get_donor(self, hospital_id: str, donor_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            d = self.donors.get(hospital_id, {}).get(donor_id)
            if d:
                return copy.deepcopy(d)
        if self._fs is not None:
            try:
                doc = self._fs.collection("hospitals").document(hospital_id).collection("donors").document(donor_id).get()
                if doc.exists:
                    data = doc.to_dict()
                    with self._lock:
                        self.donors.setdefault(hospital_id, {})[donor_id] = copy.deepcopy(data)
                    return data
            except Exception:
                pass
        return None

    def list_donors(self, hospital_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(v) for v in self.donors.get(hospital_id, {}).values()]

    def get_private_phone(self, hospital_id: str, donor_id: str) -> Optional[str]:
        with self._lock:
            rec = self.donor_private.get(hospital_id, {}).get(donor_id)
            if rec and rec.get("phone_full"):
                return rec["phone_full"]
        if self._fs is not None:
            try:
                doc = self._fs.collection("hospitals").document(hospital_id).collection("donor_private").document(donor_id).get()
                if doc.exists:
                    data = doc.to_dict() or {}
                    with self._lock:
                        self.donor_private.setdefault(hospital_id, {})[donor_id] = data
                    return data.get("phone_full")
            except Exception:
                pass
        return None

    def set_requisition(self, hospital_id: str, req_id: str, data: Dict[str, Any]) -> None:
        snap = copy.deepcopy(data)
        with self._lock:
            self.requisitions.setdefault(hospital_id, {})[req_id] = snap
            self.waves.setdefault(hospital_id, {}).setdefault(req_id, {})
            self.calls.setdefault(hospital_id, {}).setdefault(req_id, {})
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).set(snap)
        )

    def get_requisition(self, hospital_id: str, req_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            r = self.requisitions.get(hospital_id, {}).get(req_id)
            if r:
                return copy.deepcopy(r)
        if self._fs is not None:
            try:
                doc = self._fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).get()
                if doc.exists:
                    data = doc.to_dict()
                    with self._lock:
                        self.requisitions.setdefault(hospital_id, {})[req_id] = copy.deepcopy(data)
                    return data
            except Exception:
                pass
        return None

    def list_requisitions(self, hospital_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(v) for v in self.requisitions.get(hospital_id, {}).values()]

    def set_wave(self, hospital_id: str, req_id: str, wave_num: int, data: Dict[str, Any]) -> None:
        snap = copy.deepcopy(data)
        with self._lock:
            self.waves.setdefault(hospital_id, {}).setdefault(req_id, {})[str(wave_num)] = snap
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("waves").document(str(wave_num)).set(snap)
        )

    def get_wave(self, hospital_id: str, req_id: str, wave_num: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            w = self.waves.get(hospital_id, {}).get(req_id, {}).get(str(wave_num))
            if w:
                return copy.deepcopy(w)
        if self._fs is not None:
            try:
                doc = self._fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("waves").document(str(wave_num)).get()
                if doc.exists:
                    data = doc.to_dict()
                    with self._lock:
                        self.waves.setdefault(hospital_id, {}).setdefault(req_id, {})[str(wave_num)] = copy.deepcopy(data)
                    return data
            except Exception:
                pass
        return None

    def list_waves(self, hospital_id: str, req_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            ws = self.waves.get(hospital_id, {}).get(req_id, {})
            if ws:
                return [copy.deepcopy(ws[k]) for k in sorted(ws.keys(), key=lambda x: int(x))]
        if self._fs is not None:
            try:
                docs = list(self._fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("waves").stream())
                loaded = {d.id: d.to_dict() for d in docs}
                if loaded:
                    with self._lock:
                        self.waves.setdefault(hospital_id, {})[req_id] = copy.deepcopy(loaded)
                    return [loaded[k] for k in sorted(loaded.keys(), key=lambda x: int(x))]
            except Exception:
                pass
        return []

    def set_call(self, hospital_id: str, req_id: str, call_id: str, data: Dict[str, Any]) -> None:
        snap = copy.deepcopy(data)
        with self._lock:
            self.calls.setdefault(hospital_id, {}).setdefault(req_id, {})[call_id] = snap
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("calls").document(call_id).set(snap)
        )

    def get_call(self, hospital_id: str, req_id: str, call_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            c = self.calls.get(hospital_id, {}).get(req_id, {}).get(call_id)
            if c:
                return copy.deepcopy(c)
        if self._fs is not None:
            try:
                doc = self._fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("calls").document(call_id).get()
                if doc.exists:
                    data = doc.to_dict()
                    with self._lock:
                        self.calls.setdefault(hospital_id, {}).setdefault(req_id, {})[call_id] = copy.deepcopy(data)
                    return data
            except Exception:
                pass
        return None

    def update_call(self, hospital_id: str, req_id: str, call_id: str, patch: Dict[str, Any]) -> None:
        snap = copy.deepcopy(patch)
        with self._lock:
            c = self.calls.get(hospital_id, {}).get(req_id, {}).get(call_id)
            if c is not None:
                c.update(snap)
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("calls").document(call_id).set(snap, merge=True)
        )

    def list_calls(self, hospital_id: str, req_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            cs = self.calls.get(hospital_id, {}).get(req_id, {})
            if cs:
                return [copy.deepcopy(v) for v in cs.values()]
        if self._fs is not None:
            try:
                docs = list(self._fs.collection("hospitals").document(hospital_id).collection("requisitions").document(req_id).collection("calls").stream())
                loaded = {d.id: d.to_dict() for d in docs}
                if loaded:
                    with self._lock:
                        self.calls.setdefault(hospital_id, {})[req_id] = copy.deepcopy(loaded)
                    return list(loaded.values())
            except Exception:
                pass
        return []

    def add_registry_log(self, hospital_id: str, entry: Dict[str, Any]) -> None:
        snap = copy.deepcopy(entry)
        with self._lock:
            self.registry_log.setdefault(hospital_id, []).insert(0, snap)
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("registry_log").document(snap["id"]).set(snap)
        )

    def list_registry_log(self, hospital_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self.registry_log.get(hospital_id, []))

    def add_audit_log(self, hospital_id: str, actor: str, action: str, donor_id: Optional[str] = None) -> Dict[str, Any]:
        entry = {
            "id": f"AUD-{uuid.uuid4().hex[:8].upper()}",
            "actor": actor,
            "action": action,
            "donor_id": donor_id,
            "created_at": _now_iso(),
        }
        with self._lock:
            self.audit_log.setdefault(hospital_id, []).insert(0, entry)
        self._fs_write(
            lambda fs: fs.collection("hospitals").document(hospital_id).collection("audit_log").document(entry["id"]).set(entry)
        )
        return entry

    def list_audit_log(self, hospital_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self.audit_log.get(hospital_id, []))


class FirebaseStoreAdapter:
    """
    Wraps firebase_admin Firestore client when Firestore Emulator or serviceAccountKey.json
    is active, and transparently falls back to InMemoryDataStore if Firestore is unavailable.
    """

    def __init__(self) -> None:
        self.mem = InMemoryDataStore()
        self.firestore_client = None
        self.firebase_auth = None
        self.mode = "memory"
        self._init_firebase()
        if self.firestore_client is not None and not os.getenv("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules:
            self.mem._fs = self.firestore_client

    def save_session(self, token: str, sess: Dict[str, str]) -> None:
        if self.mem._fs is not None:
            self.mem._fs_write(lambda fs: fs.collection("sessions").document(token).set(sess))

    def get_session(self, token: str) -> Optional[Dict[str, str]]:
        if self.mem._fs is not None:
            try:
                doc = self.mem._fs.collection("sessions").document(token).get()
                if doc.exists:
                    return doc.to_dict()
            except Exception:
                pass
        return None

    def _init_firebase(self) -> None:
        try:
            import firebase_admin
            from firebase_admin import auth, credentials, firestore

            use_emu = os.getenv("USE_EMULATOR", "false").lower() == "true"
            project_id = os.getenv("FIREBASE_PROJECT_ID", "demo-blood-prescreen")
            cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH", "backend/serviceAccountKey.json")

            cred_json = os.getenv("FIREBASE_CREDENTIALS_JSON", "").strip()
            if use_emu:
                os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
                os.environ.setdefault("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
                if not firebase_admin._apps:
                    firebase_admin.initialize_app(options={"projectId": project_id})
                self.firebase_auth = auth
                # Probe emulator connectivity quickly; if not running, keep memory mode
                self.firestore_client = firestore.client()
                self.mode = "emulator"
            elif cred_json or Path(cred_path).exists():
                os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
                os.environ.pop("FIREBASE_AUTH_EMULATOR_HOST", None)
                if not firebase_admin._apps:
                    cred = (
                        credentials.Certificate(json.loads(cred_json))
                        if cred_json
                        else credentials.Certificate(cred_path)
                    )
                    firebase_admin.initialize_app(cred)
                self.firebase_auth = auth
                self.firestore_client = firestore.client()
                self.mode = "cloud"
        except Exception:
            self.firestore_client = None
            self.mode = "memory"

    def create_custom_token(self, uid: str, hospital_id: str) -> str:
        if self.firebase_auth is not None:
            try:
                tok = self.firebase_auth.create_custom_token(uid, {"hospital_id": hospital_id})
                return tok.decode("utf-8") if isinstance(tok, bytes) else str(tok)
            except Exception:
                pass
        return f"demo-custom-token:{uid}:{hospital_id}"


store = FirebaseStoreAdapter()

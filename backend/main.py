"""FastAPI backend for Voice-First Urgent Blood & Platelet Pre-Screening (Single-Link Flow)."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.config import (
    DEMO_COORDINATOR_CODE,
    DEMO_HOSPITAL_ID,
    DEMO_HOSPITAL_NAME,
    MEDICAL_CLEARANCE_BANNER,
    NOT_ASSESSED_BY_DESK,
    PUBLIC_BASE_URL,
)
from backend.parser import parse_donor_utterance
from backend.rules import evaluate_call
from backend.store import mask_phone, store
from backend.wave_engine import (
    AUTO_STOP_CLOSING_SMS,
    QUESTIONS_DATA,
    apply_self_cleaning_registry,
    confirm_and_check_autostop,
    transition_call_state,
)

_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV)

app = FastAPI(
    title="USaveBlood API",
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_perf_logger = logging.getLogger("blood-prescreening-backend")


@app.middleware("http")
async def _log_server_timing(request: Request, call_next: Any) -> Any:
    t0 = time.perf_counter()
    response = await call_next(request)
    server_ms = (time.perf_counter() - t0) * 1000.0
    _perf_logger.info(
        "server_ms=%.2f method=%s path=%s status=%s",
        server_ms,
        request.method,
        request.url.path,
        response.status_code,
    )
    response.headers["X-Server-Ms"] = f"{server_ms:.2f}"
    return response

_SESSIONS: Dict[str, Dict[str, str]] = {}


@app.on_event("startup")
def _startup() -> None:
    if store.mode == "memory":
        store.mem.reset_hospital(DEMO_HOSPITAL_ID)
    if not store.mem.get_hospital(DEMO_HOSPITAL_ID):
        store.mem.set_hospital(
            DEMO_HOSPITAL_ID,
            {
                "id": DEMO_HOSPITAL_ID,
                "name": DEMO_HOSPITAL_NAME,
                "location": "Visakhapatnam",
                "verified": True,
            },
        )


def _now_dt() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _now_iso() -> str:
    return _now_dt().isoformat()


def require_coordinator(
    authorization: Optional[str] = Header(default=None),
    x_agent_key: Optional[str] = Header(default=None),
) -> Dict[str, str]:
    agent_secret = os.getenv("AGENT_SECRET", "").strip()
    lk_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if x_agent_key and (
        (agent_secret and x_agent_key == agent_secret)
        or (lk_secret and x_agent_key == lk_secret)
    ):
        return {"hospital_id": DEMO_HOSPITAL_ID, "actor": "LiveKit Voice Agent"}

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Coordinator verification required.")
    token = authorization.split(" ", 1)[1].strip()
    sess = _SESSIONS.get(token)
    if not sess:
        sess = store.get_session(token)
        if sess:
            _SESSIONS[token] = sess
    if not sess:
        raise HTTPException(status_code=401, detail="Invalid or expired coordinator session.")
    return sess


VALID_BLOOD_GROUPS = {"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"}
GENERIC_HOSPITAL_NAMES = {"", "hospital", "the hospital", "clinic", "blood bank"}
PHONE_RE = re.compile(r"^[6-9][0-9]{9}$")

_SPOKEN_DIGITS = {
    "zero": "0", "oh": "0", "o": "0",
    "one": "1", "won": "1",
    "two": "2", "to": "2", "too": "2",
    "three": "3", "tree": "3",
    "four": "4", "for": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8", "ate": "8",
    "nine": "9",
}


def _normalize_spoken_phone(raw: str) -> str:
    """Convert spoken phone strings like '9 double 4 0 4 1 0 triple 1' into digits."""
    tokens = re.findall(r"[a-zA-Z]+|\d", (raw or "").lower())
    out: List[str] = []
    mult = 1
    for tok in tokens:
        if tok in ("double", "dubble"):
            mult = 2
            continue
        if tok in ("triple", "thiple", "tripple"):
            mult = 3
            continue
        d = tok if tok.isdigit() else _SPOKEN_DIGITS.get(tok)
        if d is not None:
            out.append(d * mult)
            mult = 1
        else:
            mult = 1
    digits = "".join(out)
    if len(digits) > 10:
        digits = digits[-10:]
    return digits


def _extract_hospital_city(location: str) -> tuple[str, str]:
    loc = (location or "").strip()
    if "," in loc:
        parts = [p.strip() for p in loc.split(",") if p.strip()]
        if len(parts) >= 2:
            return parts[0], ", ".join(parts[1:])
    return loc, loc


def _validate_requisition_fields(
    *,
    blood_group: str,
    component: str,
    units_needed: int,
    travel_window_minutes: int,
    hospital_location: str,
    city: str = "",
) -> Dict[str, Any]:
    bg_raw = (blood_group or "").strip().upper()
    bg_raw = (
        bg_raw.replace("_POSITIVE", "+")
        .replace("_NEGATIVE", "-")
        .replace("POSITIVE", "+")
        .replace("NEGATIVE", "-")
        .replace("PLUS", "+")
        .replace("MINUS", "-")
        .replace(" ", "")
    )
    if bg_raw not in VALID_BLOOD_GROUPS:
        raise HTTPException(status_code=400, detail="Please say the blood group letter, then positive or negative.")

    comp_up = (component or "").strip().upper()
    if "PLATELET" in comp_up or "SDP" in comp_up:
        comp = "PLATELETS"
    elif "BLOOD" in comp_up:
        comp = "WHOLE_BLOOD"
    else:
        raise HTTPException(status_code=400, detail="I can only set up regular blood or platelets here.")

    if units_needed > 5:
        raise HTTPException(status_code=400, detail="I can request five at a time. Shall I put five?")
    if units_needed < 1:
        raise HTTPException(status_code=400, detail="Units needed must be between 1 and 5.")

    if travel_window_minutes <= 0:
        raise HTTPException(status_code=400, detail="Should donors reach within one hour or two hours?")
    tw = 60 if travel_window_minutes <= 60 else (120 if travel_window_minutes <= 180 else 0)
    if tw == 0:
        raise HTTPException(status_code=400, detail="Should donors reach within one hour or two hours?")

    city_clean = (city or "").strip()
    hosp_raw = (hospital_location or "").strip()
    if city_clean:
        hosp_name = hosp_raw.rstrip(",").strip()
        city_name = city_clean
    elif "," in hosp_raw:
        parts = [p.strip() for p in hosp_raw.split(",") if p.strip()]
        hosp_name = parts[0] if parts else ""
        city_name = ", ".join(parts[1:]) if len(parts) >= 2 else ""
    else:
        hosp_name = hosp_raw
        city_name = ""

    if hosp_name.lower() in GENERIC_HOSPITAL_NAMES:
        raise HTTPException(status_code=400, detail="Which hospital and city is this for?")
    if not city_name:
        # Allow multi-word hospital names that already include the place (e.g. "Anakapalle Government Hospital")
        if len(hosp_name.split()) >= 2 and hosp_name.lower() != "government hospital":
            return {
                "blood_group": bg_raw,
                "component": comp,
                "units_needed": int(units_needed),
                "travel_window_minutes": tw,
                "hospital_location": hosp_name,
            }
        raise HTTPException(status_code=400, detail="Which city is the hospital in?")

    return {
        "blood_group": bg_raw,
        "component": comp,
        "units_needed": int(units_needed),
        "travel_window_minutes": tw,
        "hospital_location": f"{hosp_name}, {city_name}",
    }


def _format_question(q_key: str, lang: str, hospital_location: str) -> str:
    tpl = QUESTIONS_DATA["questions"][q_key].get(lang, QUESTIONS_DATA["questions"][q_key]["English"])
    hosp, city = _extract_hospital_city(hospital_location)
    return tpl.replace("{city}", city or hosp).replace("{hospital}", hosp or hospital_location)


def _format_closing(key: str, lang: str, name: str, hospital_location: str, date_str: Optional[str] = None) -> str:
    tpl = QUESTIONS_DATA["closings"][key].get(lang, QUESTIONS_DATA["closings"][key]["English"])
    hosp, _ = _extract_hospital_city(hospital_location)
    safe_name = name if name and name != "Donor (In Call)" else "friend"
    return (
        tpl.replace("{name}", safe_name)
        .replace("{hospital}", hosp or hospital_location)
        .replace("{date}", date_str or "")
    )


class LoginRequest(BaseModel):
    hospital_id: str
    coordinator_code: str


class CreateLinkRequisitionRequest(BaseModel):
    component: str = Field(default="WHOLE_BLOOD")
    blood_group: str = Field(default="B-")
    units_needed: int = Field(default=1)
    travel_window_minutes: int = Field(default=60)
    hospital_location: str = Field(default=DEMO_HOSPITAL_NAME)
    city: str = Field(default="")
    language: str = Field(default="English")


class UpdateRequisitionRequest(BaseModel):
    component: Optional[str] = None
    blood_group: Optional[str] = None
    units_needed: Optional[int] = None
    travel_window_minutes: Optional[int] = None
    hospital_location: Optional[str] = None
    city: Optional[str] = None


class LiveKitTokenRequest(BaseModel):
    mode: str = Field(default="coordinator_intake")
    requisition_id: Optional[str] = None
    call_id: Optional[str] = None
    language: str = Field(default="English")


class CallAnswerRequest(BaseModel):
    transcript: Optional[str] = None
    current_question: Optional[str] = None
    structured_fields: Dict[str, Any] = Field(default_factory=dict)


class CallFlagRequest(BaseModel):
    reason: str = "Agent unable to understand donor after 2 tries; flagged for human coordinator."


class UnmaskRequest(BaseModel):
    requisition_id: str


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "banner": MEDICAL_CLEARANCE_BANNER,
        "livekit_configured": bool(os.getenv("LIVEKIT_URL") and os.getenv("LIVEKIT_API_KEY") and os.getenv("LIVEKIT_API_SECRET")),
        "gemini_configured": bool(os.getenv("GOOGLE_API_KEY")),
    }


@app.post("/api/auth/login")
def login(req: LoginRequest) -> Dict[str, Any]:
    hosp_id = req.hospital_id.strip().upper()
    code = req.coordinator_code.strip()
    if hosp_id != DEMO_HOSPITAL_ID or code != DEMO_COORDINATOR_CODE:
        raise HTTPException(status_code=401, detail="Invalid Hospital ID or Coordinator Code.")

    session_token = f"sess-{uuid.uuid4().hex}"
    sess_data = {"hospital_id": hosp_id, "actor": f"Coordinator ({hosp_id})"}
    _SESSIONS[session_token] = sess_data
    store.save_session(session_token, sess_data)
    firebase_custom_token = store.create_custom_token(uid=f"coord-{hosp_id}", hospital_id=hosp_id)
    store.mem.add_audit_log(hosp_id, f"Coordinator ({hosp_id})", "login")
    return {
        "session_token": session_token,
        "firebase_custom_token": firebase_custom_token,
        "hospital": store.mem.get_hospital(hosp_id),
        "banner": MEDICAL_CLEARANCE_BANNER,
    }


@app.post("/api/intake/create-link")
def create_requisition_link(
    req: CreateLinkRequisitionRequest,
    sess: Dict[str, str] = Depends(require_coordinator),
) -> Dict[str, Any]:
    """Create a requisition with ONE public donor screening link (no contact info required)."""
    hosp_id = sess["hospital_id"]
    validated = _validate_requisition_fields(
        blood_group=req.blood_group,
        component=req.component,
        units_needed=req.units_needed,
        travel_window_minutes=req.travel_window_minutes,
        hospital_location=req.hospital_location,
        city=req.city,
    )
    req_id = f"req-{uuid.uuid4().hex[:8]}"
    req_num = f"REQ-{_now_dt().strftime('%Y')}-{uuid.uuid4().hex[:3].upper()}"

    req_doc = {
        "id": req_id,
        "requisition_number": req_num,
        "component": validated["component"],
        "blood_group": validated["blood_group"],
        "units_needed": validated["units_needed"],
        "travel_window_minutes": validated["travel_window_minutes"],
        "hospital_location": validated["hospital_location"],
        "languages": [req.language],
        "status": "ACTIVE",
        "created_at": _now_iso(),
        "join_url": f"{PUBLIC_BASE_URL}/?join={req_id}" if PUBLIC_BASE_URL else None,
    }
    store.mem.set_requisition(hosp_id, req_id, req_doc)
    store.mem.set_wave(
        hosp_id,
        req_id,
        1,
        {
            "wave_number": 1,
            "started_at": _now_iso(),
            "stopped_at": None,
            "stop_reason": None,
            "confirmed_count": 0,
            "target": validated["units_needed"] + 1,
            "selected_count": 0,
            "time_to_first_confirmed_sec": None,
        },
    )
    store.mem.add_audit_log(hosp_id, sess["actor"], "requisition_link_created")
    return {"requisition": req_doc}


@app.patch("/api/requisitions/{req_id}")
def update_requisition(
    req_id: str,
    patch: UpdateRequisitionRequest,
    sess: Dict[str, str] = Depends(require_coordinator),
) -> Dict[str, Any]:
    """Update requisition fields from coordinator UI with the same B2 validation."""
    hosp_id = sess["hospital_id"]
    existing = store.mem.get_requisition(hosp_id, req_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Requisition not found.")
    validated = _validate_requisition_fields(
        blood_group=patch.blood_group if patch.blood_group is not None else existing["blood_group"],
        component=patch.component if patch.component is not None else existing["component"],
        units_needed=patch.units_needed if patch.units_needed is not None else existing["units_needed"],
        travel_window_minutes=(
            patch.travel_window_minutes
            if patch.travel_window_minutes is not None
            else existing["travel_window_minutes"]
        ),
        hospital_location=(
            patch.hospital_location if patch.hospital_location is not None else existing["hospital_location"]
        ),
        city=patch.city or "",
    )
    existing.update(validated)
    store.mem.set_requisition(hosp_id, req_id, existing)
    wave = store.mem.get_wave(hosp_id, req_id, 1)
    if wave:
        wave["target"] = validated["units_needed"] + 1
        store.mem.set_wave(hosp_id, req_id, 1, wave)
    store.mem.add_audit_log(hosp_id, sess["actor"], "requisition_updated")
    return {"requisition": existing}


@app.get("/api/join/{req_id}")
def get_public_join_info(req_id: str) -> Dict[str, Any]:
    """Public requisition summary when a donor opens /?join=<req_id> on their device."""
    hosp_id = DEMO_HOSPITAL_ID
    req = store.mem.get_requisition(hosp_id, req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Donation request link not found or expired.")
    calls = store.mem.list_calls(hosp_id, req_id)
    confirmed_count = sum(1 for c in calls if c["state"] == "CONFIRMED")
    waves = store.mem.list_waves(hosp_id, req_id)
    is_filled = confirmed_count >= (int(req["units_needed"]) + 1) or any(w.get("stopped_at") for w in waves)
    return {
        "requisition_id": req["id"],
        "requisition_number": req["requisition_number"],
        "hospital_location": req["hospital_location"],
        "component": req["component"],
        "blood_group": req["blood_group"],
        "units_needed": req["units_needed"],
        "travel_window_minutes": req["travel_window_minutes"],
        "status": "REQUIREMENT_FILLED" if is_filled else req["status"],
        "banner": MEDICAL_CLEARANCE_BANNER,
    }


@app.post("/api/join/{req_id}/start")
def start_public_donor_join(req_id: str, language: str = "English") -> Dict[str, Any]:
    """
    Create a real donor call session when a donor taps Start Voice Screening on /?join=<req_id>.
    Returns a LiveKit token scoped to this donor's room.
    """
    lk_url = os.getenv("LIVEKIT_URL", "").strip()
    lk_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    lk_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if not (lk_url and lk_key and lk_secret):
        raise HTTPException(
            status_code=400,
            detail="Voice keys not set: configure LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, and GOOGLE_API_KEY to enable live voice calls.",
        )

    from livekit import api as lk_api

    hosp_id = DEMO_HOSPITAL_ID
    req = store.mem.get_requisition(hosp_id, req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Donation request not found.")

    donor_id = f"D-{uuid.uuid4().hex[:6].upper()}"
    donor = {
        "id": donor_id,
        "name": "Donor (In Call)",
        "phone_masked": "Pending",
        "blood_group": req["blood_group"],
        "gender": "M",
        "age": None,
        "weight_kg": None,
        "city": req["hospital_location"],
        "city_status": "IN_CITY",
        "distance_km": None,
        "eta_minutes": None,
        "language": language,
        "opted_in": True,
        "donations": [],
        "last_nsaid_at": None,
        "eligibility_lock_date": {"WHOLE_BLOOD": None, "PLATELETS": None},
    }
    store.mem.set_donor(hosp_id, donor_id, donor, phone_full="")

    call_id = f"CALL-{uuid.uuid4().hex[:6].upper()}"
    room_name = f"donor-{call_id}"
    call_doc = {
        "id": call_id,
        "wave_number": 1,
        "donor_id": donor_id,
        "donor_name": "Donor (In Call)",
        "phone_masked": "Pending",
        "distance_km": None,
        "eta_minutes": None,
        "language": language,
        "state": "PRE_SCREENING",
        "started_at": _now_iso(),
        "ended_at": None,
        "outcome": None,
        "reason": None,
        "failed_rule": None,
        "next_eligible_date": None,
        "checklist": [],
        "not_assessed": [],
        "donor_confirmed": False,
        "livekit_room": room_name,
        "answers": {},
        "asked_keys": [],
        "unclear_count": 0,
        "step_index": 1,
        "step_total": 11,
    }
    store.mem.set_call(hosp_id, req_id, call_id, call_doc)

    first_q_key = "donor_name"
    first_q_text = QUESTIONS_DATA["questions"][first_q_key].get(language, QUESTIONS_DATA["questions"][first_q_key]["English"])

    metadata = json.dumps(
        {
            "mode": "donor_join",
            "hospital_id": hosp_id,
            "requisition_id": req_id,
            "wave_number": 1,
            "call_id": call_id,
            "donor_id": donor_id,
            "component": req["component"],
            "blood_group": req["blood_group"],
            "travel_window_minutes": req["travel_window_minutes"],
            "hospital_location": req["hospital_location"],
            "language": language,
            "first_question": first_q_text,
        }
    )

    token = (
        lk_api.AccessToken(lk_key, lk_secret)
        .with_identity(f"donor-{donor_id}")
        .with_name("Donor")
        .with_metadata(metadata)
        .with_grants(
            lk_api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
        .to_jwt()
    )
    return {"token": token, "url": lk_url, "room_name": room_name, "call_id": call_id, "donor_id": donor_id}


@app.post("/api/livekit/token")
def mint_coordinator_token(req: LiveKitTokenRequest, sess: Dict[str, str] = Depends(require_coordinator)) -> Dict[str, Any]:
    lk_url = os.getenv("LIVEKIT_URL", "").strip()
    lk_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    lk_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if not (lk_url and lk_key and lk_secret):
        raise HTTPException(
            status_code=400,
            detail="Voice keys not set: configure LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, and GOOGLE_API_KEY to enable live voice calls.",
        )

    from livekit import api as lk_api

    hosp_id = sess["hospital_id"]
    room_name = f"intake-{uuid.uuid4().hex[:8]}"
    metadata = json.dumps(
        {
            "mode": "coordinator_intake",
            "hospital_id": hosp_id,
            "language": req.language,
        }
    )
    token = (
        lk_api.AccessToken(lk_key, lk_secret)
        .with_identity(f"coord-{uuid.uuid4().hex[:6]}")
        .with_name("Hospital Coordinator")
        .with_metadata(metadata)
        .with_grants(
            lk_api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
        .to_jwt()
    )
    return {"token": token, "url": lk_url, "room_name": room_name}


@app.get("/api/requisitions/{req_id}")
def get_requisition_state(req_id: str, sess: Dict[str, str] = Depends(require_coordinator)) -> Dict[str, Any]:
    hosp_id = sess["hospital_id"]
    req = store.mem.get_requisition(hosp_id, req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Requisition not found.")
    waves = store.mem.list_waves(hosp_id, req_id)
    calls = store.mem.list_calls(hosp_id, req_id)
    reg_log = store.mem.list_registry_log(hosp_id)

    confirmed = sorted(
        [c for c in calls if c["state"] == "CONFIRMED"],
        key=lambda x: int(x.get("eta_minutes") or 999),
    )
    deferred_or_other = [
        c for c in calls if c["state"] in ("DEFERRED", "NO_ANSWER", "FLAGGED_FOR_HUMAN", "AUTO_STOPPED")
    ]
    answered_count = sum(1 for c in calls if c["state"] in ("PRE_SCREENING", "CONFIRMED", "DEFERRED", "FLAGGED_FOR_HUMAN"))
    completed_count = sum(1 for c in calls if c["state"] in ("CONFIRMED", "DEFERRED"))
    auto_stop_wave = next((w for w in waves if w.get("stopped_at")), None)

    summary = {
        "calls_placed": len(calls),
        "answered": answered_count,
        "confirmed": len(confirmed),
        "deferred": sum(1 for c in calls if c["state"] == "DEFERRED"),
        "flagged_for_human": sum(1 for c in calls if c["state"] == "FLAGGED_FOR_HUMAN"),
        "auto_stopped": sum(1 for c in calls if c["state"] == "AUTO_STOPPED"),
        "auto_stop_timestamp": auto_stop_wave["stopped_at"] if auto_stop_wave else None,
        "screening_completion_rate": round((completed_count / answered_count) * 100, 1) if answered_count else 0.0,
    }

    return {
        "requisition": req,
        "waves": waves,
        "calls": calls,
        "confirmed": confirmed,
        "deferred": deferred_or_other,
        "registry_log": reg_log,
        "summary": summary,
        "banner": MEDICAL_CLEARANCE_BANNER,
        "not_assessed": NOT_ASSESSED_BY_DESK,
    }


@app.post("/api/calls/{req_id}/{call_id}/answer")
async def submit_call_answer(
    req_id: str,
    call_id: str,
    req_body: CallAnswerRequest,
    sess: Dict[str, str] = Depends(require_coordinator),
) -> Dict[str, Any]:
    hosp_id = sess["hospital_id"]
    requisition = store.mem.get_requisition(hosp_id, req_id)
    call = store.mem.get_call(hosp_id, req_id, call_id)
    if not requisition or not call:
        raise HTTPException(status_code=404, detail="Requisition or call not found.")

    if call["state"] in ("CONFIRMED", "DEFERRED", "FLAGGED_FOR_HUMAN", "AUTO_STOPPED"):
        lang = call.get("language", "English")
        st = call["state"]
        donor_obj = store.mem.get_donor(hosp_id, call["donor_id"]) or {}
        if st == "DEFERRED":
            close_key = "DEFERRED" if call.get("next_eligible_date") else "DEFERRED_NO_DATE"
            line = _format_closing(close_key, lang, donor_obj.get("name", ""), requisition["hospital_location"], call.get("next_eligible_date"))
        else:
            line = _format_closing(st, lang, donor_obj.get("name", ""), requisition["hospital_location"])
        return {
            "status": st,
            "next_question": None,
            "closing_line": line,
            "say": line,
            "final": True,
        }

    donor = store.mem.get_donor(hosp_id, call["donor_id"]) or {}
    answers = dict(call.get("answers") or {})
    asked_keys = list(call.get("asked_keys") or [])
    lang = call.get("language", "English")

    now = _now_dt()
    q_key = req_body.current_question or (asked_keys[-1] if asked_keys else None)

    parsed_fields: Dict[str, Any] = {}
    if req_body.transcript:
        parsed_fields = parse_donor_utterance(req_body.transcript, current_question=q_key or "")
    for k, v in (req_body.structured_fields or {}).items():
        if v is not None:
            parsed_fields[k] = v

    # Save donor name, phone & gender if provided during the call
    if parsed_fields.get("donor_name"):
        name_val = str(parsed_fields.pop("donor_name")).strip()
        store.mem.update_donor(hosp_id, donor["id"], {"name": name_val})
        store.mem.update_call(hosp_id, req_id, call_id, {"donor_name": name_val})
        donor["name"] = name_val
        if "donor_name" not in asked_keys:
            asked_keys.append("donor_name")
    if parsed_fields.get("phone_full"):
        phone_val = _normalize_spoken_phone(str(parsed_fields.pop("phone_full")))
        if PHONE_RE.match(phone_val):
            masked = mask_phone(phone_val)
            store.mem.set_donor(hosp_id, donor["id"], donor, phone_full=phone_val)
            store.mem.update_donor(hosp_id, donor["id"], {"phone_masked": masked})
            store.mem.update_call(hosp_id, req_id, call_id, {"phone_masked": masked})
            if "phone_full" not in asked_keys:
                asked_keys.append("phone_full")
        else:
            msg = "Please say your 10 digit mobile number again, slowly."
            return {
                "status": "PRE_SCREENING",
                "current_question_key": "phone_full",
                "next_question": msg,
                "say": msg,
                "final": False,
                "closing_line": None,
                "step_index": min(len(asked_keys) + 1, 11),
                "step_total": 11,
                "checklist": [],
            }
    if parsed_fields.get("gender"):
        g_raw = str(parsed_fields.pop("gender")).strip().upper()
        g_val = "F" if g_raw.startswith("F") or "FEMALE" in g_raw or "WOMAN" in g_raw else "M"
        store.mem.update_donor(hosp_id, donor["id"], {"gender": g_val})
        donor["gender"] = g_val
        if "gender" not in asked_keys:
            asked_keys.append("gender")

    if parsed_fields:
        answers.update(parsed_fields)
        for field_key in ("in_city", "age", "weight_kg", "eta_minutes", "donor_confirmed"):
            if field_key in parsed_fields and field_key not in asked_keys:
                asked_keys.append(field_key)
        if any(k in parsed_fields for k in ("last_wb_days_ago", "last_donation_days_ago")) and "last_wb" not in asked_keys:
            asked_keys.append("last_wb")
        if any(k in parsed_fields for k in ("last_sdp_days_ago", "last_sdp_hours_ago")) and "last_sdp" not in asked_keys:
            asked_keys.append("last_sdp")
        if (
            any(k in parsed_fields for k in ("last_wb_days_ago", "last_sdp_days_ago", "last_sdp_hours_ago", "last_donation_days_ago"))
            and "sdp_intervals" not in asked_keys
        ):
            asked_keys.append("sdp_intervals")
        if any(k in parsed_fields for k in ("nsaid_72h", "nsaid_hours_ago", "took_paracetamol_only")) and "nsaid_check" not in asked_keys:
            asked_keys.append("nsaid_check")
        if any(k in parsed_fields for k in ("fever", "alcohol_24h", "alcohol_hours_ago", "fasting")) and "health_lifestyle" not in asked_keys:
            asked_keys.append("health_lifestyle")
        if q_key and q_key not in asked_keys:
            asked_keys.append(q_key)

    is_sdp = requisition["component"] == "PLATELETS"
    full_seq = (
        ["donor_name", "gender", "in_city", "age", "weight_kg", "sdp_intervals", "nsaid_check", "health_lifestyle", "eta_minutes", "phone_full", "donor_confirmed"]
        if is_sdp
        else ["donor_name", "gender", "in_city", "age", "weight_kg", "last_wb", "last_sdp", "health_lifestyle", "eta_minutes", "phone_full", "donor_confirmed"]
    )
    nxt = next((k for k in full_seq if k not in asked_keys), None)

    step_total = len(full_seq)
    step_index = min(len(asked_keys) + (1 if nxt else 0), step_total)

    eval_res = evaluate_call(requisition["component"], donor, answers, requisition, now)
    store.mem.update_call(
        hosp_id,
        req_id,
        call_id,
        {"answers": answers, "asked_keys": asked_keys, "unclear_count": 0, "step_index": step_index, "step_total": step_total},
    )

    # Fail ONLY if the failed rule was actually asked and answered
    failed_rule = eval_res.get("failed_rule")
    rule_was_answered = bool(
        failed_rule
        and (
            failed_rule in asked_keys
            or (failed_rule == "age" and answers.get("age") is not None)
            or (failed_rule == "weight_kg" and answers.get("weight_kg") is not None)
            or (failed_rule == "in_city" and answers.get("in_city") is False)
            or (failed_rule == "nsaid_check" and (answers.get("nsaid_72h") is True or answers.get("nsaid_hours_ago") is not None or answers.get("fever") is True or answers.get("alcohol_24h") is True or answers.get("fasting") is True))
            or (failed_rule == "health_lifestyle" and (answers.get("fever") is True or answers.get("alcohol_24h") is True or answers.get("fasting") is True))
        )
    )

    if eval_res["status"] == "DEFERRED" and rule_was_answered:
        apply_self_cleaning_registry(store.mem, hosp_id, donor["id"], answers, eval_res, now)
        transition_call_state(
            store.mem,
            hosp_id,
            req_id,
            call_id,
            "DEFERRED",
            {
                "outcome": "DEFERRED",
                "reason": eval_res["reason"],
                "failed_rule": eval_res["failed_rule"],
                "next_eligible_date": eval_res["next_eligible_date"],
                "checklist": eval_res["checklist"],
                "not_assessed": eval_res["not_assessed"],
                "donor_confirmed": False,
            },
        )
        close_key = "DEFERRED" if eval_res.get("next_eligible_date") else "DEFERRED_NO_DATE"
        closing_line = _format_closing(
            close_key,
            lang,
            donor.get("name", ""),
            requisition["hospital_location"],
            eval_res.get("next_eligible_date"),
        )
        return {
            "status": "DEFERRED",
            "reason": eval_res["reason"],
            "next_eligible_date": eval_res["next_eligible_date"],
            "next_question": None,
            "closing_line": closing_line,
            "say": closing_line,
            "final": True,
            "step_index": step_index,
            "step_total": step_total,
            "checklist": eval_res["checklist"],
        }

    if nxt is not None:
        if nxt not in asked_keys:
            asked_keys.append(nxt)
            store.mem.update_call(hosp_id, req_id, call_id, {"asked_keys": asked_keys})
        q_text = _format_question(nxt, lang, requisition["hospital_location"])
        return {
            "status": "PRE_SCREENING",
            "current_question_key": nxt,
            "next_question": q_text,
            "say": q_text,
            "final": False,
            "closing_line": None,
            "step_index": step_index,
            "step_total": step_total,
            "checklist": eval_res["checklist"],
        }

    if eval_res["status"] == "DEFERRED":
        apply_self_cleaning_registry(store.mem, hosp_id, donor["id"], answers, eval_res, now)
        transition_call_state(
            store.mem,
            hosp_id,
            req_id,
            call_id,
            "DEFERRED",
            {
                "outcome": "DEFERRED",
                "reason": eval_res["reason"],
                "failed_rule": eval_res["failed_rule"],
                "next_eligible_date": eval_res["next_eligible_date"],
                "checklist": eval_res["checklist"],
                "not_assessed": eval_res["not_assessed"],
                "donor_confirmed": False,
            },
        )
        close_key = "DEFERRED" if eval_res.get("next_eligible_date") else "DEFERRED_NO_DATE"
        closing_line = _format_closing(
            close_key,
            lang,
            donor.get("name", ""),
            requisition["hospital_location"],
            eval_res.get("next_eligible_date"),
        )
        return {
            "status": "DEFERRED",
            "reason": eval_res["reason"],
            "next_eligible_date": eval_res["next_eligible_date"],
            "next_question": None,
            "closing_line": closing_line,
            "say": closing_line,
            "final": True,
            "step_index": step_total,
            "step_total": step_total,
            "checklist": eval_res["checklist"],
        }

    if answers.get("eta_minutes") is not None:
        store.mem.update_call(hosp_id, req_id, call_id, {"eta_minutes": int(answers["eta_minutes"])})

    confirmed_ok = await confirm_and_check_autostop(
        store.mem,
        hosp_id,
        req_id,
        int(call["wave_number"]),
        call_id,
        eval_res,
        actor=sess["actor"],
    )
    if not confirmed_ok:
        line = _format_closing("AUTO_STOPPED", lang, donor.get("name", ""), requisition["hospital_location"])
        return {
            "status": "AUTO_STOPPED",
            "next_question": None,
            "closing_line": line,
            "say": line,
            "final": True,
            "step_index": step_total,
            "step_total": step_total,
        }
    line = _format_closing("CONFIRMED", lang, donor.get("name", ""), requisition["hospital_location"])
    return {
        "status": "CONFIRMED",
        "reason": "Confirmed (pre-screened)",
        "next_question": None,
        "closing_line": line,
        "say": line,
        "final": True,
        "step_index": step_total,
        "step_total": step_total,
        "checklist": eval_res["checklist"],
    }


@app.post("/api/calls/{req_id}/{call_id}/flag")
def flag_call_for_human(
    req_id: str,
    call_id: str,
    req_body: CallFlagRequest,
    sess: Dict[str, str] = Depends(require_coordinator),
) -> Dict[str, Any]:
    hosp_id = sess["hospital_id"]
    requisition = store.mem.get_requisition(hosp_id, req_id)
    call = store.mem.get_call(hosp_id, req_id, call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found.")
    transition_call_state(
        store.mem,
        hosp_id,
        req_id,
        call_id,
        "FLAGGED_FOR_HUMAN",
        {"outcome": "FLAGGED_FOR_HUMAN", "reason": req_body.reason},
    )
    lang = call.get("language", "English")
    line = _format_closing(
        "FLAGGED_FOR_HUMAN",
        lang,
        call.get("donor_name", ""),
        requisition["hospital_location"] if requisition else "",
    )
    return {
        "status": "FLAGGED_FOR_HUMAN",
        "closing_line": line,
        "say": line,
        "final": True,
    }


@app.post("/api/donors/{donor_id}/unmask")
def unmask_donor(
    donor_id: str,
    req: UnmaskRequest,
    sess: Dict[str, str] = Depends(require_coordinator),
) -> Dict[str, Any]:
    calls = store.mem.list_calls(sess["hospital_id"], req.requisition_id)
    confirmed = any(c["donor_id"] == donor_id and c.get("donor_confirmed") is True for c in calls)
    if not confirmed:
        raise HTTPException(status_code=403, detail="Unmask denied: donor has not explicitly confirmed.")
    phone_full = store.mem.get_private_phone(sess["hospital_id"], donor_id)
    if not phone_full:
        raise HTTPException(status_code=404, detail="Private phone record not provided.")
    audit = store.mem.add_audit_log(sess["hospital_id"], sess["actor"], "unmask", donor_id=donor_id)
    return {"donor_id": donor_id, "phone_full": phone_full, "audit_id": audit["id"]}


@app.get("/api/requisitions/{req_id}/export.csv")
def export_csv(req_id: str, sess: Dict[str, str] = Depends(require_coordinator)) -> StreamingResponse:
    hosp_id = sess["hospital_id"]
    data = get_requisition_state(req_id, sess)
    req = data["requisition"]
    store.mem.add_audit_log(hosp_id, sess["actor"], "export")

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(["Requisition", req["requisition_number"], "Location", req["hospital_location"], "Component", req["component"], "Blood Group", req["blood_group"], "Notice", MEDICAL_CLEARANCE_BANNER])
    writer.writerow([])
    writer.writerow(["CONFIRMED (PRE-SCREENED) DONORS"])
    writer.writerow(["Name", "Masked Phone", "Language", "ETA (mins)", "Status", "Not Assessed (Left to Medical Officer)"])
    for c in data["confirmed"]:
        writer.writerow([
            c["donor_name"],
            c["phone_masked"],
            c["language"],
            c.get("eta_minutes") or "",
            "Confirmed (pre-screened)",
            ", ".join(NOT_ASSESSED_BY_DESK),
        ])
    writer.writerow([])
    writer.writerow(["DEFERRED / OTHER CALLS"])
    writer.writerow(["Name", "Masked Phone", "State", "Reason", "Next Eligible Date"])
    for c in data["deferred"]:
        writer.writerow([
            c["donor_name"],
            c["phone_masked"],
            c["state"],
            c.get("reason") or "",
            c.get("next_eligible_date") or "",
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={req['requisition_number']}_readiness.csv"},
    )


@app.post("/api/demo/reset")
def reset_all(sess: Dict[str, str] = Depends(require_coordinator)) -> Dict[str, Any]:
    store.mem.reset_hospital(DEMO_HOSPITAL_ID)
    store.mem.set_hospital(
        DEMO_HOSPITAL_ID,
        {
            "id": DEMO_HOSPITAL_ID,
            "name": DEMO_HOSPITAL_NAME,
            "location": "Visakhapatnam",
            "verified": True,
        },
    )
    return {"status": "cleared"}


_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    _ASSETS_DIR = _FRONTEND_DIST / "assets"
    if _ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> Any:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found.")
        candidate = _FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_FRONTEND_DIST / "index.html"))

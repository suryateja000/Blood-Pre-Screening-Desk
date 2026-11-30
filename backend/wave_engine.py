"""
Wave engine, strict call state machine, self-cleaning registry, and atomic Auto-Stop.
"""

from __future__ import annotations

import asyncio
import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from backend.config import (
    NSAID_FREE_HOURS,
    WAVE_MAX_DONORS,
)
from backend.rules import compute_component_locks, evaluate_call
from backend.store import InMemoryDataStore, store

QUESTIONS_PATH = Path(__file__).resolve().parent / "questions.json"
with QUESTIONS_PATH.open("r", encoding="utf-8") as _f:
    QUESTIONS_DATA = json.load(_f)

ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    "QUEUED": {"PRE_ALERT_SENT", "AUTO_STOPPED"},
    "PRE_ALERT_SENT": {"RINGING", "AUTO_STOPPED"},
    "RINGING": {"PRE_SCREENING", "NO_ANSWER", "AUTO_STOPPED"},
    "PRE_SCREENING": {"CONFIRMED", "DEFERRED", "FLAGGED_FOR_HUMAN", "AUTO_STOPPED"},
    "CONFIRMED": set(),
    "DEFERRED": set(),
    "NO_ANSWER": set(),
    "FLAGGED_FOR_HUMAN": set(),
    "AUTO_STOPPED": set(),
}

ACTIVE_STATES = {"QUEUED", "PRE_ALERT_SENT", "RINGING", "PRE_SCREENING"}

AUTO_STOP_CLOSING_SMS = (
    "Thank you for your time. The requirement is now met and you do not need to come. "
    "We will call you again when needed."
)

# Per-wave locks and running asyncio task registry
_WAVE_LOCKS: Dict[str, asyncio.Lock] = {}
_WAVE_TASKS: Dict[str, List[asyncio.Task[Any]]] = {}


def _get_wave_lock(key: str) -> asyncio.Lock:
    if key not in _WAVE_LOCKS:
        _WAVE_LOCKS[key] = asyncio.Lock()
    return _WAVE_LOCKS[key]


def _now_dt() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _now_iso() -> str:
    return _now_dt().isoformat()


def transition_call_state(
    mem: InMemoryDataStore,
    hospital_id: str,
    req_id: str,
    call_id: str,
    new_state: str,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    call = mem.get_call(hospital_id, req_id, call_id)
    if not call:
        raise KeyError(f"Call {call_id} not found")
    current = call["state"]
    if new_state not in ALLOWED_TRANSITIONS.get(current, set()):
        raise ValueError(f"Invalid state transition: {current} -> {new_state}")
    patch: Dict[str, Any] = {"state": new_state}
    if extra:
        patch.update(extra)
    if new_state in ("CONFIRMED", "DEFERRED", "NO_ANSWER", "FLAGGED_FOR_HUMAN", "AUTO_STOPPED"):
        patch.setdefault("ended_at", _now_iso())
    mem.update_call(hospital_id, req_id, call_id, patch)
    return mem.get_call(hospital_id, req_id, call_id)  # type: ignore[return-value]


def select_wave_donors(
    donors: List[Dict[str, Any]],
    requisition: Dict[str, Any],
    already_called_ids: Set[str],
    now: datetime,
) -> List[Dict[str, Any]]:
    comp = str(requisition.get("component") or "WHOLE_BLOOD").upper()
    if comp in ("SDP", "PLATELETS/SDP"):
        comp = "PLATELETS"
    bg = requisition.get("blood_group")
    max_eta = int(requisition.get("travel_window_minutes") or 120)
    today_iso = now.date().isoformat()

    eligible: List[Dict[str, Any]] = []
    for d in donors:
        if d["id"] in already_called_ids:
            continue
        if d.get("blood_group") != bg:
            continue
        if not d.get("opted_in", True):
            continue
        if d.get("city_status") != "IN_CITY":
            continue
        if int(d.get("eta_minutes") or 999) > max_eta:
            continue
        locks = d.get("eligibility_lock_date") or {}
        lock_date = locks.get(comp)
        if lock_date and str(lock_date) > today_iso:
            continue
        if comp == "PLATELETS" and d.get("last_nsaid_at"):
            try:
                nsaid_dt = datetime.fromisoformat(str(d["last_nsaid_at"]).replace("Z", "+00:00")).replace(tzinfo=None)
                if (now - nsaid_dt).total_seconds() < NSAID_FREE_HOURS * 3600:
                    continue
            except Exception:
                pass
        eligible.append(d)

    eligible.sort(key=lambda x: (float(x.get("distance_km") or 999), int(x.get("eta_minutes") or 999)))
    return eligible[:WAVE_MAX_DONORS]


def _build_simulated_answers(donor: Dict[str, Any]) -> Dict[str, Any]:
    sim = donor.get("simulation") or {}
    answers: Dict[str, Any] = {
        "in_city": True,
        "donor_confirmed": bool(sim.get("willing", True)),
        "eta_minutes": donor.get("eta_minutes"),
    }
    if sim.get("moved_to"):
        answers["in_city"] = False
        answers["relocated_to"] = sim["moved_to"]
    if sim.get("donated_days_ago") is not None:
        answers["last_donation_days_ago"] = sim["donated_days_ago"]
        answers["last_donation_type"] = "WHOLE_BLOOD"
    if sim.get("fever") is True:
        answers["fever"] = True
    if sim.get("nsaid_hours_ago") is not None:
        answers["nsaid_hours_ago"] = sim["nsaid_hours_ago"]
    if sim.get("weight_kg") is not None:
        answers["weight_kg"] = sim["weight_kg"]
    return answers


def apply_self_cleaning_registry(
    mem: InMemoryDataStore,
    hospital_id: str,
    donor_id: str,
    answers: Dict[str, Any],
    eval_result: Dict[str, Any],
    now: datetime,
) -> None:
    donor = mem.get_donor(hospital_id, donor_id)
    if not donor:
        return
    updates = eval_result.get("registry_updates") or []
    if not updates:
        return

    patch: Dict[str, Any] = {}
    new_locks = eval_result.get("component_locks") or compute_component_locks(donor, answers, now)

    for u in updates:
        field = u["field"]
        if field == "city_status":
            patch["city_status"] = "RELOCATED"
        elif field == "eligibility_lock_date":
            donations = list(donor.get("donations") or [])
            if answers.get("last_donation_days_ago") is not None:
                donations.insert(
                    0,
                    {
                        "date": (now - timedelta(days=float(answers["last_donation_days_ago"]))).replace(microsecond=0).isoformat(),
                        "type": str(answers.get("last_donation_type") or "WHOLE_BLOOD").upper(),
                    },
                )
                patch["donations"] = donations
            patch["eligibility_lock_date"] = new_locks
        elif field == "last_nsaid_at":
            patch["last_nsaid_at"] = u["new_value"]
            locks = dict(donor.get("eligibility_lock_date") or {"WHOLE_BLOOD": None, "PLATELETS": None})
            locks["PLATELETS"] = new_locks.get("PLATELETS")
            patch["eligibility_lock_date"] = locks

        mem.add_registry_log(
            hospital_id,
            {
                "id": f"REG-{uuid.uuid4().hex[:8].upper()}",
                "donor_id": donor_id,
                "donor_name": donor["name"],
                "field": field,
                "old_value": u.get("old_value"),
                "new_value": u.get("new_value"),
                "reason": u.get("reason"),
                "self_reported": True,
                "created_at": _now_iso(),
            },
        )

    if patch:
        mem.update_donor(hospital_id, donor_id, patch)


async def confirm_and_check_autostop(
    mem: InMemoryDataStore,
    hospital_id: str,
    req_id: str,
    wave_num: int,
    call_id: str,
    eval_result: Dict[str, Any],
    actor: str = "Wave Engine",
) -> bool:
    """
    Atomically confirm a call and trigger Auto-Stop exactly once when
    confirmed_count == target (units_needed + 1).
    Returns True if call was confirmed, False if wave was already stopped.
    """
    lock = _get_wave_lock(f"{hospital_id}:{req_id}:{wave_num}")
    async with lock:
        wave = mem.get_wave(hospital_id, req_id, wave_num)
        call = mem.get_call(hospital_id, req_id, call_id)
        if not wave or not call:
            return False
        if call["state"] not in ACTIVE_STATES:
            return False

        target = int(wave["target"])
        # Count total confirmed across all waves for this requisition
        all_calls = mem.list_calls(hospital_id, req_id)
        total_confirmed = sum(1 for c in all_calls if c["state"] == "CONFIRMED")

        if total_confirmed >= target or wave.get("stopped_at"):
            transition_call_state(
                mem,
                hospital_id,
                req_id,
                call_id,
                "AUTO_STOPPED",
                {
                    "outcome": "AUTO_STOPPED",
                    "reason": AUTO_STOP_CLOSING_SMS,
                    "closing_sms": AUTO_STOP_CLOSING_SMS,
                },
            )
            return False

        transition_call_state(
            mem,
            hospital_id,
            req_id,
            call_id,
            "CONFIRMED",
            {
                "outcome": "Confirmed (pre-screened)",
                "reason": "Confirmed (pre-screened)",
                "next_eligible_date": None,
                "checklist": eval_result["checklist"],
                "not_assessed": eval_result["not_assessed"],
                "donor_confirmed": True,
            },
        )

        new_wave_confirmed = int(wave.get("confirmed_count", 0)) + 1
        new_total_confirmed = total_confirmed + 1
        wave_patch: Dict[str, Any] = {"confirmed_count": new_wave_confirmed}
        if wave.get("time_to_first_confirmed_sec") is None:
            try:
                started = datetime.fromisoformat(wave["started_at"])
                wave_patch["time_to_first_confirmed_sec"] = round((_now_dt() - started).total_seconds(), 2)
            except Exception:
                pass

        if new_total_confirmed >= target and not wave.get("stopped_at"):
            stop_ts = _now_iso()
            wave_patch["stopped_at"] = stop_ts
            wave_patch["stop_reason"] = f"Auto-stopped: target of {target} confirmed donors ({target - 1} units + 1 backup) reached."
            wave.update(wave_patch)
            mem.set_wave(hospital_id, req_id, wave_num, wave)

            # Cancel every remaining active call in this requisition
            for other in mem.list_calls(hospital_id, req_id):
                if other["id"] != call_id and other["state"] in ACTIVE_STATES:
                    transition_call_state(
                        mem,
                        hospital_id,
                        req_id,
                        other["id"],
                        "AUTO_STOPPED",
                        {
                            "outcome": "AUTO_STOPPED",
                            "reason": AUTO_STOP_CLOSING_SMS,
                            "closing_sms": AUTO_STOP_CLOSING_SMS,
                        },
                    )
            req = mem.get_requisition(hospital_id, req_id)
            if req:
                req["status"] = "AUTO_STOPPED"
                mem.set_requisition(hospital_id, req_id, req)
            mem.add_audit_log(hospital_id, actor, "auto_stop", donor_id=call["donor_id"])
        else:
            wave.update(wave_patch)
            mem.set_wave(hospital_id, req_id, wave_num, wave)

        return True


async def _simulate_single_call(
    mem: InMemoryDataStore,
    hospital_id: str,
    req_id: str,
    wave_num: int,
    call_id: str,
    fast_mode: bool = False,
) -> None:
    try:
        ring_delay = 0.05 if fast_mode else random.uniform(2.0, 4.5)
        screen_delay = 0.05 if fast_mode else random.uniform(3.5, 7.0)

        call = mem.get_call(hospital_id, req_id, call_id)
        if not call or call["state"] != "QUEUED":
            return
        transition_call_state(mem, hospital_id, req_id, call_id, "PRE_ALERT_SENT")
        await asyncio.sleep(0.02 if fast_mode else 0.4)

        call = mem.get_call(hospital_id, req_id, call_id)
        if not call or call["state"] != "PRE_ALERT_SENT":
            return
        transition_call_state(mem, hospital_id, req_id, call_id, "RINGING")
        await asyncio.sleep(ring_delay)

        call = mem.get_call(hospital_id, req_id, call_id)
        if not call or call["state"] != "RINGING":
            return

        # Keep custom donors (D-CUST-*) and the primary live candidate waiting in RINGING
        # during interactive mode so the user can answer via LiveKit Mic or Typed Fallback.
        if not fast_mode and (call.get("is_live_candidate") or str(call.get("donor_id", "")).startswith("D-CUST-")):
            return

        donor = mem.get_donor(hospital_id, call["donor_id"])
        req = mem.get_requisition(hospital_id, req_id)
        if not donor or not req:
            return

        sim = donor.get("simulation") or {}
        if not sim.get("answers_call", True):
            transition_call_state(
                mem,
                hospital_id,
                req_id,
                call_id,
                "NO_ANSWER",
                {"outcome": "NO_ANSWER", "reason": "No answer after ringing"},
            )
            return

        transition_call_state(mem, hospital_id, req_id, call_id, "PRE_SCREENING")
        await asyncio.sleep(screen_delay)

        call = mem.get_call(hospital_id, req_id, call_id)
        if not call or call["state"] != "PRE_SCREENING":
            return

        now = _now_dt()
        answers = _build_simulated_answers(donor)
        eval_res = evaluate_call(req["component"], donor, answers, req, now)
        apply_self_cleaning_registry(mem, hospital_id, donor["id"], answers, eval_res, now)

        if eval_res["status"] == "CONFIRMED":
            await confirm_and_check_autostop(mem, hospital_id, req_id, wave_num, call_id, eval_res)
        else:
            transition_call_state(
                mem,
                hospital_id,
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
    except asyncio.CancelledError:
        return


async def launch_wave(
    mem: InMemoryDataStore,
    hospital_id: str,
    req_id: str,
    wave_num: int,
    actor: str,
    fast_mode: bool = False,
) -> Dict[str, Any]:
    req = mem.get_requisition(hospital_id, req_id)
    if not req:
        raise KeyError("Requisition not found")

    all_donors = mem.list_donors(hospital_id)
    existing_calls = mem.list_calls(hospital_id, req_id)
    already_called = {c["donor_id"] for c in existing_calls}

    now = _now_dt()
    selected = select_wave_donors(all_donors, req, already_called, now)
    target = int(req["units_needed"]) + 1

    wave_doc = {
        "wave_number": wave_num,
        "started_at": _now_iso(),
        "stopped_at": None,
        "stop_reason": None,
        "confirmed_count": 0,
        "target": target,
        "selected_count": len(selected),
        "time_to_first_confirmed_sec": None,
    }
    mem.set_wave(hospital_id, req_id, wave_num, wave_doc)
    mem.add_audit_log(hospital_id, actor, "wave_launch")

    tasks: List[asyncio.Task[Any]] = []
    for idx, d in enumerate(selected):
        call_id = f"CALL-W{wave_num}-{idx + 1:02d}-{uuid.uuid4().hex[:4].upper()}"
        call_doc = {
            "id": call_id,
            "wave_number": wave_num,
            "donor_id": d["id"],
            "donor_name": d["name"],
            "phone_masked": d["phone_masked"],
            "distance_km": d["distance_km"],
            "eta_minutes": d["eta_minutes"],
            "language": d["language"],
            "state": "QUEUED",
            "started_at": _now_iso(),
            "ended_at": None,
            "outcome": None,
            "reason": None,
            "failed_rule": None,
            "next_eligible_date": None,
            "checklist": [],
            "not_assessed": [],
            "donor_confirmed": False,
            "livekit_room": None,
            "answers": {},
            "asked_keys": [],
            "unclear_count": 0,
            "is_live_candidate": idx == 0,
        }
        mem.set_call(hospital_id, req_id, call_id, call_doc)
        task = asyncio.create_task(_simulate_single_call(mem, hospital_id, req_id, wave_num, call_id, fast_mode=fast_mode))
        tasks.append(task)

    _WAVE_TASKS[f"{hospital_id}:{req_id}:{wave_num}"] = tasks
    return {"wave": wave_doc, "calls_created": len(selected)}

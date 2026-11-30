"""
Pure deterministic NBTC pre-screening rule engine.
Zero AI calls and zero database calls.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.config import (
    ALCOHOL_FREE_HOURS,
    NOT_ASSESSED_BY_DESK,
    NSAID_FREE_HOURS,
    SDP_MAX_AGE,
    SDP_MAX_APHERESIS_PER_7_DAYS,
    SDP_MIN_AGE,
    SDP_MIN_DAYS_AFTER_WHOLE_BLOOD,
    SDP_MIN_HOURS_BETWEEN_APHERESIS,
    SDP_MIN_WEIGHT_KG,
    WB_GAP_FEMALE_DAYS,
    WB_GAP_MALE_DAYS,
    WB_MAX_AGE,
    WB_MAX_AGE_FIRST_TIME,
    WB_MIN_AGE,
    WB_MIN_DAYS_AFTER_APHERESIS,
    WB_MIN_WEIGHT_KG,
)


def _to_naive_utc(dt: datetime | str) -> datetime:
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _extract_donations(donor: Dict[str, Any], answers: Dict[str, Any], now_dt: datetime) -> List[Dict[str, Any]]:
    """Combine donor.donations with any self-reported donation in answers."""
    donations: List[Dict[str, Any]] = []
    for d in donor.get("donations") or []:
        if d and d.get("date") and d.get("type"):
            donations.append({"date": _to_naive_utc(d["date"]), "type": str(d["type"]).upper()})

    # Support self-reported donation override from answers
    if answers.get("last_donation_days_ago") is not None:
        days = float(answers["last_donation_days_ago"])
        dtype = str(answers.get("last_donation_type") or "WHOLE_BLOOD").upper()
        donations.append({"date": now_dt - timedelta(days=days), "type": dtype})
    if answers.get("last_wb_days_ago") is not None:
        days = float(answers["last_wb_days_ago"])
        donations.append({"date": now_dt - timedelta(days=days), "type": "WHOLE_BLOOD"})
    if answers.get("last_sdp_hours_ago") is not None:
        hrs = float(answers["last_sdp_hours_ago"])
        donations.append({"date": now_dt - timedelta(hours=hrs), "type": "PLATELETS"})
    elif answers.get("last_sdp_days_ago") is not None:
        days = float(answers["last_sdp_days_ago"])
        donations.append({"date": now_dt - timedelta(days=days), "type": "PLATELETS"})

    donations.sort(key=lambda x: x["date"], reverse=True)
    return donations


def compute_component_locks(
    donor: Dict[str, Any],
    answers: Dict[str, Any],
    now: datetime | str,
) -> Dict[str, Optional[str]]:
    """
    Compute per-component next eligible lock dates (ISO date strings) from donations & NSAID.
    Per-component isolation: NSAID locks PLATELETS only, never WHOLE_BLOOD.
    """
    now_dt = _to_naive_utc(now)
    donations = _extract_donations(donor, answers, now_dt)
    gender = str(donor.get("gender") or "M").upper()
    wb_gap = WB_GAP_FEMALE_DAYS if gender == "F" else WB_GAP_MALE_DAYS

    wb_dates: List[datetime] = []
    sdp_dates: List[datetime] = []

    wb_donations = [d["date"] for d in donations if d["type"] == "WHOLE_BLOOD"]
    sdp_donations = [d["date"] for d in donations if d["type"] == "PLATELETS"]

    if wb_donations:
        latest_wb = wb_donations[0]
        cand_wb = latest_wb + timedelta(days=wb_gap)
        if cand_wb > now_dt:
            wb_dates.append(cand_wb)
        cand_sdp = latest_wb + timedelta(days=SDP_MIN_DAYS_AFTER_WHOLE_BLOOD)
        if cand_sdp > now_dt:
            sdp_dates.append(cand_sdp)

    if sdp_donations:
        latest_sdp = sdp_donations[0]
        cand_wb_from_sdp = latest_sdp + timedelta(days=WB_MIN_DAYS_AFTER_APHERESIS)
        if cand_wb_from_sdp > now_dt:
            wb_dates.append(cand_wb_from_sdp)

        cand_sdp_48h = latest_sdp + timedelta(hours=SDP_MIN_HOURS_BETWEEN_APHERESIS)
        if cand_sdp_48h > now_dt:
            sdp_dates.append(cand_sdp_48h)

        # If 2+ platelet donations in last 7 days, lock until older one turns 7 days old
        recent_7d = [dt for dt in sdp_donations if (now_dt - dt).total_seconds() < 7 * 86400]
        if len(recent_7d) >= SDP_MAX_APHERESIS_PER_7_DAYS:
            older_in_window = recent_7d[SDP_MAX_APHERESIS_PER_7_DAYS - 1]
            cand_7d = older_in_window + timedelta(days=7)
            if cand_7d > now_dt:
                sdp_dates.append(cand_7d)

    # NSAID check (locks PLATELETS only, never WHOLE_BLOOD)
    nsaid_dt: Optional[datetime] = None
    if answers.get("nsaid_hours_ago") is not None:
        nsaid_dt = now_dt - timedelta(hours=float(answers["nsaid_hours_ago"]))
    elif answers.get("nsaid_72h") is True:
        nsaid_dt = now_dt
    elif donor.get("last_nsaid_at"):
        nsaid_dt = _to_naive_utc(donor["last_nsaid_at"])

    if nsaid_dt is not None:
        cand_nsaid = nsaid_dt + timedelta(hours=NSAID_FREE_HOURS)
        if cand_nsaid > now_dt:
            sdp_dates.append(cand_nsaid)

    wb_lock = max(wb_dates).date().isoformat() if wb_dates else None
    sdp_lock = max(sdp_dates).date().isoformat() if sdp_dates else None
    return {"WHOLE_BLOOD": wb_lock, "PLATELETS": sdp_lock}


def _defer(
    failed_rule: str,
    reason: str,
    next_eligible_date: Optional[str],
    component_locks: Dict[str, Optional[str]],
    checklist: List[Dict[str, Any]],
    registry_updates: List[Dict[str, Any]],
) -> Dict[str, Any]:
    for item in checklist:
        if item["key"] == failed_rule:
            item["status"] = "fail"
            item["detail"] = reason
    return {
        "status": "DEFERRED",
        "failed_rule": failed_rule,
        "reason": reason,
        "next_eligible_date": next_eligible_date,
        "component_locks": component_locks,
        "checklist": checklist,
        "not_assessed": NOT_ASSESSED_BY_DESK,
        "registry_updates": registry_updates,
    }


def _mark_pass(checklist: List[Dict[str, Any]], key: str, detail: str) -> None:
    for item in checklist:
        if item["key"] == key:
            item["status"] = "pass"
            item["detail"] = detail


def evaluate_whole_blood(
    donor: Dict[str, Any],
    answers: Dict[str, Any],
    requisition: Dict[str, Any],
    now: datetime | str,
) -> Dict[str, Any]:
    """
    Pure deterministic Whole Blood NBTC pre-screening evaluator.
    Runs rules in strict order and stops at the first failure.
    """
    now_dt = _to_naive_utc(now)
    donor = donor or {}
    answers = answers or {}
    requisition = requisition or {}
    locks = compute_component_locks(donor, answers, now_dt)
    donations = _extract_donations(donor, answers, now_dt)
    registry_updates: List[Dict[str, Any]] = []

    checklist = [
        {"key": "in_city", "label": "Currently in city", "status": "pending", "detail": ""},
        {"key": "age", "label": "Age 18–65 (18–60 first-time)", "status": "pending", "detail": ""},
        {"key": "weight_kg", "label": f"Weight >= {WB_MIN_WEIGHT_KG} kg", "status": "pending", "detail": ""},
        {"key": "last_wb", "label": "Whole Blood gap (90d M / 120d F)", "status": "pending", "detail": ""},
        {"key": "last_sdp", "label": f"No platelet apheresis in last {WB_MIN_DAYS_AFTER_APHERESIS}d", "status": "pending", "detail": ""},
        {"key": "health_lifestyle", "label": "No fever, alcohol (24h), or fasting", "status": "pending", "detail": ""},
        {"key": "eta_minutes", "label": "ETA within travel window", "status": "pending", "detail": ""},
        {"key": "donor_confirmed", "label": "Explicit confirmation", "status": "pending", "detail": ""},
    ]

    # 1. Currently in city
    in_city = answers.get("in_city")
    if in_city is False or (in_city is None and donor.get("city_status") == "RELOCATED"):
        reloc_city = answers.get("relocated_to") or "another city"
        if donor.get("city_status") != "RELOCATED" or answers.get("in_city") is False:
            registry_updates.append({
                "field": "city_status",
                "old_value": donor.get("city_status", "IN_CITY"),
                "new_value": "RELOCATED",
                "reason": f"Relocated to {reloc_city}",
            })
        return _defer("in_city", f"Relocated to {reloc_city}", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "in_city", "In city")

    # 2. Age (18-65, or 18-60 first-time)
    age = answers.get("age") if answers.get("age") is not None else donor.get("age")
    is_first_time = answers.get("is_first_time")
    if is_first_time is None:
        is_first_time = len([d for d in donations if d["type"] in ("WHOLE_BLOOD", "PLATELETS")]) == 0
    max_age = WB_MAX_AGE_FIRST_TIME if is_first_time else WB_MAX_AGE
    if age is None or age < WB_MIN_AGE or age > max_age:
        return _defer(
            "age",
            f"Age {age} outside {WB_MIN_AGE}–{max_age} yrs{' (first-time)' if is_first_time else ''}",
            None,
            locks,
            checklist,
            registry_updates,
        )
    _mark_pass(checklist, "age", f"{age} yrs")

    # 3. Weight >= 45 kg
    weight = answers.get("weight_kg") if answers.get("weight_kg") is not None else donor.get("weight_kg")
    if weight is None or float(weight) < WB_MIN_WEIGHT_KG:
        return _defer(
            "weight_kg",
            f"Weight {weight} kg below {WB_MIN_WEIGHT_KG} kg minimum",
            None,
            locks,
            checklist,
            registry_updates,
        )
    _mark_pass(checklist, "weight_kg", f"{weight} kg")

    # 4. Whole Blood gap (90d male, 120d female) — checks WHOLE_BLOOD donations specifically
    gender = str(donor.get("gender") or "M").upper()
    wb_gap = WB_GAP_FEMALE_DAYS if gender == "F" else WB_GAP_MALE_DAYS
    wb_donations = [d["date"] for d in donations if d["type"] == "WHOLE_BLOOD"]
    if wb_donations:
        days_since_wb = (now_dt - wb_donations[0]).total_seconds() / 86400.0
        if days_since_wb < wb_gap:
            next_dt = (wb_donations[0] + timedelta(days=wb_gap)).date().isoformat()
            if answers.get("last_donation_days_ago") is not None or answers.get("last_wb_days_ago") is not None:
                registry_updates.append({
                    "field": "eligibility_lock_date",
                    "old_value": str(donor.get("eligibility_lock_date")),
                    "new_value": str(locks),
                    "reason": f"Self-reported Whole Blood {int(days_since_wb)}d ago",
                })
            return _defer(
                "last_wb",
                f"Within {wb_gap}-day Whole Blood gap ({int(days_since_wb)}d ago)",
                next_dt,
                locks,
                checklist,
                registry_updates,
            )
    _mark_pass(checklist, "last_wb", f">= {wb_gap}d gap OK")

    # 5. No platelet apheresis in last 7 days
    sdp_donations = [d["date"] for d in donations if d["type"] == "PLATELETS"]
    if sdp_donations:
        days_since_sdp = (now_dt - sdp_donations[0]).total_seconds() / 86400.0
        if days_since_sdp < WB_MIN_DAYS_AFTER_APHERESIS:
            next_dt = (sdp_donations[0] + timedelta(days=WB_MIN_DAYS_AFTER_APHERESIS)).date().isoformat()
            if answers.get("last_sdp_days_ago") is not None or answers.get("last_sdp_hours_ago") is not None:
                registry_updates.append({
                    "field": "eligibility_lock_date",
                    "old_value": str(donor.get("eligibility_lock_date")),
                    "new_value": str(locks),
                    "reason": f"Self-reported platelet apheresis {int(days_since_sdp)}d ago",
                })
            return _defer(
                "last_sdp",
                f"Platelet apheresis {int(days_since_sdp)}d ago; {WB_MIN_DAYS_AFTER_APHERESIS}d required before Whole Blood",
                next_dt,
                locks,
                checklist,
                registry_updates,
            )
    _mark_pass(checklist, "last_sdp", f"No apheresis in last {WB_MIN_DAYS_AFTER_APHERESIS}d")

    # 6. Fever/illness, alcohol (24h), fasting
    if answers.get("fever") is True:
        registry_updates.append({
            "field": "health_note",
            "old_value": None,
            "new_value": "FEVER_REPORTED",
            "reason": "Self-reported fever/illness (logged without hard lock date)",
        })
        return _defer("health_lifestyle", "Fever or active illness reported", None, locks, checklist, registry_updates)
    alc_hrs = answers.get("alcohol_hours_ago")
    if answers.get("alcohol_24h") is True or (alc_hrs is not None and float(alc_hrs) < ALCOHOL_FREE_HOURS):
        return _defer("health_lifestyle", f"Alcohol within last {ALCOHOL_FREE_HOURS}h", None, locks, checklist, registry_updates)
    if answers.get("fasting") is True:
        return _defer("health_lifestyle", "Donor is fasting", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "health_lifestyle", "No fever, alcohol >=24h, not fasting")

    # 7. ETA within travel window
    window = int(requisition.get("travel_window_minutes") or 120)
    eta = answers.get("eta_minutes") if answers.get("eta_minutes") is not None else donor.get("eta_minutes")
    if eta is not None and int(eta) > window:
        return _defer(
            "eta_minutes",
            f"ETA {eta} mins exceeds {window}-min travel window",
            None,
            locks,
            checklist,
            registry_updates,
        )
    _mark_pass(checklist, "eta_minutes", f"ETA {eta} mins <= {window} mins")

    # 8. Explicit confirmation
    if answers.get("donor_confirmed") is False:
        return _defer("donor_confirmed", "Donor declined to come", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "donor_confirmed", "Confirmed (pre-screened)")

    return {
        "status": "CONFIRMED",
        "failed_rule": None,
        "reason": "Confirmed (pre-screened)",
        "next_eligible_date": None,
        "component_locks": locks,
        "checklist": checklist,
        "not_assessed": NOT_ASSESSED_BY_DESK,
        "registry_updates": registry_updates,
    }


def evaluate_platelets(
    donor: Dict[str, Any],
    answers: Dict[str, Any],
    requisition: Dict[str, Any],
    now: datetime | str,
) -> Dict[str, Any]:
    """
    Pure deterministic Platelets (SDP Apheresis) NBTC pre-screening evaluator.
    Runs rules in strict order and stops at the first failure.
    """
    now_dt = _to_naive_utc(now)
    donor = donor or {}
    answers = answers or {}
    requisition = requisition or {}
    locks = compute_component_locks(donor, answers, now_dt)
    donations = _extract_donations(donor, answers, now_dt)
    registry_updates: List[Dict[str, Any]] = []

    checklist = [
        {"key": "in_city", "label": "Currently in city", "status": "pending", "detail": ""},
        {"key": "age", "label": f"Age {SDP_MIN_AGE}–{SDP_MAX_AGE}", "status": "pending", "detail": ""},
        {"key": "weight_kg", "label": f"Weight >= {SDP_MIN_WEIGHT_KG} kg", "status": "pending", "detail": ""},
        {"key": "sdp_intervals", "label": "SDP >=48h (<2 in 7d) & WB >=28d", "status": "pending", "detail": ""},
        {"key": "nsaid_check", "label": f"No aspirin/NSAID in {NSAID_FREE_HOURS}h; no fever/alcohol/fasting", "status": "pending", "detail": ""},
        {"key": "eta_minutes", "label": "ETA within travel window", "status": "pending", "detail": ""},
        {"key": "donor_confirmed", "label": "Explicit confirmation", "status": "pending", "detail": ""},
    ]

    # 1. Currently in city
    in_city = answers.get("in_city")
    if in_city is False or (in_city is None and donor.get("city_status") == "RELOCATED"):
        reloc_city = answers.get("relocated_to") or "another city"
        if donor.get("city_status") != "RELOCATED" or answers.get("in_city") is False:
            registry_updates.append({
                "field": "city_status",
                "old_value": donor.get("city_status", "IN_CITY"),
                "new_value": "RELOCATED",
                "reason": f"Relocated to {reloc_city}",
            })
        return _defer("in_city", f"Relocated to {reloc_city}", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "in_city", "In city")

    # 2. Age 18-60
    age = answers.get("age") if answers.get("age") is not None else donor.get("age")
    if age is None or age < SDP_MIN_AGE or age > SDP_MAX_AGE:
        return _defer("age", f"Age {age} outside {SDP_MIN_AGE}–{SDP_MAX_AGE} yrs", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "age", f"{age} yrs")

    # 3. Weight >= 50 kg
    weight = answers.get("weight_kg") if answers.get("weight_kg") is not None else donor.get("weight_kg")
    if weight is None or float(weight) < SDP_MIN_WEIGHT_KG:
        return _defer("weight_kg", f"Weight {weight} kg below {SDP_MIN_WEIGHT_KG} kg minimum", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "weight_kg", f"{weight} kg")

    # 4. BOTH: >=48h since last PLATELETS with <2 in 7d AND >=28d since last WHOLE_BLOOD
    sdp_donations = [d["date"] for d in donations if d["type"] == "PLATELETS"]
    wb_donations = [d["date"] for d in donations if d["type"] == "WHOLE_BLOOD"]

    if sdp_donations:
        hrs_sdp = (now_dt - sdp_donations[0]).total_seconds() / 3600.0
        if hrs_sdp < SDP_MIN_HOURS_BETWEEN_APHERESIS:
            next_dt = (sdp_donations[0] + timedelta(hours=SDP_MIN_HOURS_BETWEEN_APHERESIS)).date().isoformat()
            return _defer("sdp_intervals", f"Last platelet apheresis {int(hrs_sdp)}h ago (< {SDP_MIN_HOURS_BETWEEN_APHERESIS}h)", next_dt, locks, checklist, registry_updates)
        recent_7d = [dt for dt in sdp_donations if (now_dt - dt).total_seconds() < 7 * 86400]
        if len(recent_7d) >= SDP_MAX_APHERESIS_PER_7_DAYS:
            older = recent_7d[SDP_MAX_APHERESIS_PER_7_DAYS - 1]
            next_dt = (older + timedelta(days=7)).date().isoformat()
            return _defer("sdp_intervals", f"{len(recent_7d)} platelet donations in last 7 days (max 2)", next_dt, locks, checklist, registry_updates)

    if wb_donations:
        days_wb = (now_dt - wb_donations[0]).total_seconds() / 86400.0
        if days_wb < SDP_MIN_DAYS_AFTER_WHOLE_BLOOD:
            next_dt = (wb_donations[0] + timedelta(days=SDP_MIN_DAYS_AFTER_WHOLE_BLOOD)).date().isoformat()
            if answers.get("last_donation_days_ago") is not None or answers.get("last_wb_days_ago") is not None:
                registry_updates.append({
                    "field": "eligibility_lock_date",
                    "old_value": str(donor.get("eligibility_lock_date")),
                    "new_value": str(locks),
                    "reason": f"Self-reported Whole Blood {int(days_wb)}d ago (< 28d before Platelets)",
                })
            return _defer("sdp_intervals", f"Whole Blood {int(days_wb)}d ago; {SDP_MIN_DAYS_AFTER_WHOLE_BLOOD}d required before Platelets", next_dt, locks, checklist, registry_updates)
    _mark_pass(checklist, "sdp_intervals", "SDP & WB intervals OK")

    # 5. NSAID (72h), fever, alcohol (24h), fasting
    nsaid_hrs: Optional[float] = None
    nsaid_dt: Optional[datetime] = None
    if answers.get("nsaid_hours_ago") is not None:
        nsaid_hrs = float(answers["nsaid_hours_ago"])
        nsaid_dt = now_dt - timedelta(hours=nsaid_hrs)
    elif donor.get("last_nsaid_at"):
        nsaid_dt = _to_naive_utc(donor["last_nsaid_at"])
        nsaid_hrs = (now_dt - nsaid_dt).total_seconds() / 3600.0

    if answers.get("nsaid_72h") is True or (nsaid_hrs is not None and nsaid_hrs < NSAID_FREE_HOURS):
        if nsaid_dt is None:
            nsaid_dt = now_dt
        next_dt = (nsaid_dt + timedelta(hours=NSAID_FREE_HOURS)).date().isoformat()
        if answers.get("nsaid_72h") is True or answers.get("nsaid_hours_ago") is not None:
            registry_updates.append({
                "field": "last_nsaid_at",
                "old_value": str(donor.get("last_nsaid_at")),
                "new_value": nsaid_dt.replace(microsecond=0).isoformat(),
                "reason": "NSAID within 72h (locks Platelets only)",
            })
        return _defer("nsaid_check", "NSAID within 72h", next_dt, locks, checklist, registry_updates)

    if answers.get("fever") is True:
        registry_updates.append({
            "field": "health_note",
            "old_value": None,
            "new_value": "FEVER_REPORTED",
            "reason": "Self-reported fever/illness (logged without hard lock date)",
        })
        return _defer("nsaid_check", "Fever or active illness reported", None, locks, checklist, registry_updates)

    alc_hrs = answers.get("alcohol_hours_ago")
    if answers.get("alcohol_24h") is True or (alc_hrs is not None and float(alc_hrs) < ALCOHOL_FREE_HOURS):
        return _defer("nsaid_check", f"Alcohol within last {ALCOHOL_FREE_HOURS}h", None, locks, checklist, registry_updates)

    if answers.get("fasting") is True:
        return _defer("nsaid_check", "Donor is fasting", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "nsaid_check", "No NSAID (72h), fever, alcohol, or fasting")

    # 6. ETA within travel window
    window = int(requisition.get("travel_window_minutes") or 120)
    eta = answers.get("eta_minutes") if answers.get("eta_minutes") is not None else donor.get("eta_minutes")
    if eta is not None and int(eta) > window:
        return _defer("eta_minutes", f"ETA {eta} mins exceeds {window}-min travel window", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "eta_minutes", f"ETA {eta} mins <= {window} mins")

    # 7. Explicit confirmation
    if answers.get("donor_confirmed") is False:
        return _defer("donor_confirmed", "Donor declined to come", None, locks, checklist, registry_updates)
    _mark_pass(checklist, "donor_confirmed", "Confirmed (pre-screened)")

    return {
        "status": "CONFIRMED",
        "failed_rule": None,
        "reason": "Confirmed (pre-screened)",
        "next_eligible_date": None,
        "component_locks": locks,
        "checklist": checklist,
        "not_assessed": NOT_ASSESSED_BY_DESK,
        "registry_updates": registry_updates,
    }


def evaluate_call(
    component: str,
    donor: Dict[str, Any],
    answers: Dict[str, Any],
    requisition: Dict[str, Any],
    now: datetime | str,
) -> Dict[str, Any]:
    if str(component).upper() in ("PLATELETS", "SDP", "PLATELETS/SDP"):
        return evaluate_platelets(donor, answers, requisition, now)
    return evaluate_whole_blood(donor, answers, requisition, now)


def next_question_key(
    component: str,
    asked_keys: List[str],
    donor: Dict[str, Any],
    answers: Dict[str, Any],
    requisition: Dict[str, Any],
    now: datetime | str,
) -> Optional[str]:
    """
    Determine the next question key to ask in the live call, stopping immediately
    if any answered rule already failed.
    """
    # Check if already failed
    res = evaluate_call(component, donor, answers, requisition, now)
    if res["status"] == "DEFERRED":
        return None

    is_sdp = str(component).upper() in ("PLATELETS", "SDP", "PLATELETS/SDP")
    sequence = (
        ["in_city", "sdp_intervals", "nsaid_check", "health_lifestyle", "eta_minutes", "donor_confirmed"]
        if is_sdp
        else ["in_city", "last_wb", "last_sdp", "health_lifestyle", "eta_minutes", "donor_confirmed"]
    )
    for k in sequence:
        if k not in asked_keys:
            return k
    return None

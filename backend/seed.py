"""
Seed 1 verified hospital (APOLLO-VSKP-001) and 48 fictional opt-in donors in Visakhapatnam.
Uses relative dates so the demo stays valid on any date.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from backend.config import (
    DEMO_COORDINATOR_CODE,
    DEMO_HOSPITAL_ID,
    DEMO_HOSPITAL_NAME,
    SDP_MIN_DAYS_AFTER_WHOLE_BLOOD,
    WB_GAP_FEMALE_DAYS,
    WB_GAP_MALE_DAYS,
)
from backend.store import InMemoryDataStore, mask_phone, store

LANGUAGES = ["Telugu", "Hindi", "Tamil", "Kannada", "Marathi", "English"]

INDIAN_NAMES = [
    ("Ramesh Naidu", "M"), ("Lakshmi Prasanna", "F"), ("Arjun Verma", "M"), ("Priya Sharma", "F"),
    ("Karthikeya Rao", "M"), ("Sneha Reddy", "F"), ("Venkatesh Murthy", "M"), ("Ananya Iyer", "F"),
    ("Suresh Babu", "M"), ("Deepika Joshi", "F"), ("Rohit Kulkarni", "M"), ("Meera Nair", "F"),
    ("Pranav Chowdary", "M"), ("Bhavani Devi", "F"), ("Vikram Patnaik", "M"), ("Kavya Krishnan", "F"),
    ("Nikhil Deshmukh", "M"), ("Divya Hegde", "F"), ("Siddharth Menon", "M"), ("Pooja Deshpande", "F"),
    ("Harish Gowda", "M"), ("Swathi Subramanian", "F"), ("Manoj Tiwari", "M"), ("Nandini Raju", "F"),
    ("Tarun Chatterjee", "M"), ("Revathi Pillai", "F"), ("Kiran Kumar", "M"), ("Shruti Kulkarni", "F"),
    ("Aditya Varma", "M"), ("Lavanya Shetty", "F"), ("Gaurav Mishra", "M"), ("Aishwarya Rao", "F"),
    ("Prakash Nambiar", "M"), ("Sangeetha Balaji", "F"), ("Rahul Deshmukh", "M"), ("Padma Kumari", "F"),
    ("Varun Kapoor", "M"), ("Keerthi Narayanan", "F"), ("Rajeshwar Reddy", "M"), ("Meenakshi Sundaram", "F"),
    ("Abhishek Nair", "M"), ("Sindhuja Varma", "F"), ("Chaitanya Prasad", "M"), ("Harini Venkat", "F"),
    ("Naveen Shetty", "M"), ("Vasudha Joshi", "F"), ("Srinivasulu Goud", "M"), ("Gayathri Devi", "F"),
]


def _iso_days_ago(now: datetime, days: float) -> str:
    return (now - timedelta(days=days)).replace(microsecond=0).isoformat()


def _date_plus_days(now: datetime, days: int) -> str:
    return (now + timedelta(days=days)).date().isoformat()


def _make_demo_group_donors(
    blood_group: str,
    start_idx: int,
    now: datetime,
) -> List[Dict[str, Any]]:
    """
    Create 18 donors for B- or O-:
    - 3 pre-locked for both components (eligibility_lock_date in future)
    - 15 callable with ETA <= 60 mins:
      - Nearest 10 (Wave 1, distances 1.5..10.5 km, ETA 10..28 mins):
        - 4 passing (both WB and Platelets)
        - 1 no-answer
        - 5 stale records: 1 moved city, 2 donated WB < 28d ago, 1 fever, 1 aspirin/NSAID < 72h
      - Next 5 (Wave 2, distances 12..20 km, ETA 35..52 mins):
        - 4 passing (both WB and Platelets)
        - 1 no-answer
    """
    donors: List[Dict[str, Any]] = []

    # Wave 1: 10 nearest callable donors
    # Order: 0,1,2,3 passing; 4 no-answer; 5 moved; 6,7 WB <28d; 8 fever; 9 NSAID <72h
    wave1_specs = [
        ("pass", {}),
        ("pass", {}),
        ("pass", {}),
        ("pass", {}),
        ("no_answer", {"answers_call": False}),
        ("moved", {"moved_to": "Hyderabad"}),
        ("recent_wb_1", {"donated_days_ago": 15}),
        ("recent_wb_2", {"donated_days_ago": 20}),
        ("fever", {"fever": True}),
        ("nsaid", {"nsaid_hours_ago": 24}),
    ]
    # Wave 2: 5 callable donors (4 passing, 1 no-answer)
    wave2_specs = [
        ("pass", {}),
        ("pass", {}),
        ("pass", {}),
        ("pass", {}),
        ("no_answer", {"answers_call": False}),
    ]
    # 3 pre-locked donors (skipped automatically)
    locked_specs = [
        ("locked_1", {}),
        ("locked_2", {}),
        ("locked_3", {}),
    ]

    all_specs = wave1_specs + wave2_specs + locked_specs
    for offset, (kind, sim_overrides) in enumerate(all_specs):
        name, gender = INDIAN_NAMES[(start_idx + offset) % len(INDIAN_NAMES)]
        donor_id = f"D-{blood_group.replace('-', 'NEG').replace('+', 'POS')}-{offset + 1:02d}"
        phone_full = f"98480{start_idx + offset:02d}{(offset + 10):03d}"[:10]
        lang = LANGUAGES[(start_idx + offset) % len(LANGUAGES)]

        if offset < 10:
            dist = round(1.5 + offset * 0.9, 1)
            eta = 10 + offset * 2
        elif offset < 15:
            dist = round(12.0 + (offset - 10) * 1.8, 1)
            eta = 34 + (offset - 10) * 4
        else:
            dist = round(21.0 + (offset - 15) * 1.5, 1)
            eta = 55 + (offset - 15) * 2

        if kind.startswith("locked"):
            wb_lock = _date_plus_days(now, 45)
            sdp_lock = _date_plus_days(now, 20)
            donations = [{"date": _iso_days_ago(now, 10), "type": "WHOLE_BLOOD"}]
        else:
            wb_lock = None
            sdp_lock = None
            donations = [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]

        simulation = {
            "answers_call": sim_overrides.get("answers_call", True),
            "willing": True,
        }
        for k in ("moved_to", "donated_days_ago", "fever", "nsaid_hours_ago", "weight_kg"):
            if k in sim_overrides:
                simulation[k] = sim_overrides[k]

        donors.append(
            {
                "id": donor_id,
                "name": name,
                "phone_masked": mask_phone(phone_full),
                "phone_full": phone_full,
                "blood_group": blood_group,
                "gender": gender,
                "age": 26 + (offset % 24),  # 26..49 (passes both WB and Platelets)
                "weight_kg": 58 + (offset % 18),  # >= 55 kg
                "city": "Visakhapatnam",
                "city_status": "IN_CITY",
                "distance_km": dist,
                "eta_minutes": eta,
                "language": lang,
                "opted_in": True,
                "donations": donations,
                "last_nsaid_at": None,
                "eligibility_lock_date": {"WHOLE_BLOOD": wb_lock, "PLATELETS": sdp_lock},
                "simulation": simulation,
            }
        )
    return donors


def _make_other_groups_donors(now: datetime) -> List[Dict[str, Any]]:
    """
    2 donors each for O+, A-, A+, B+, AB-, AB+ (12 donors total)
    including edge-case donors (underweight, over age, first-time 58-62, female near 120d, recent platelets).
    """
    specs = [
        ("O+", 36, {"age": 24, "weight_kg": 43, "donations": []}),  # under weight
        ("O+", 37, {"age": 67, "weight_kg": 68, "donations": [{"date": _iso_days_ago(now, 150), "type": "WHOLE_BLOOD"}]}),  # over age
        ("A-", 38, {"age": 61, "weight_kg": 64, "donations": []}),  # first-time age 61
        ("A-", 39, {"age": 59, "weight_kg": 62, "donations": []}),  # first-time age 59
        ("A+", 40, {"gender": "F", "age": 29, "weight_kg": 55, "donations": [{"date": _iso_days_ago(now, 118), "type": "WHOLE_BLOOD"}]}),  # woman near 120d
        ("A+", 41, {"age": 32, "weight_kg": 66, "donations": [{"date": _iso_days_ago(now, 5), "type": "PLATELETS"}]}),  # recent platelets 5d ago
        ("B+", 42, {"age": 30, "weight_kg": 64, "donations": [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]}),
        ("B+", 43, {"age": 34, "weight_kg": 70, "donations": [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]}),
        ("AB-", 44, {"age": 28, "weight_kg": 60, "donations": [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]}),
        ("AB-", 45, {"age": 31, "weight_kg": 63, "donations": [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]}),
        ("AB+", 46, {"age": 27, "weight_kg": 59, "donations": [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]}),
        ("AB+", 47, {"age": 35, "weight_kg": 72, "donations": [{"date": _iso_days_ago(now, 140), "type": "WHOLE_BLOOD"}]}),
    ]
    donors: List[Dict[str, Any]] = []
    for i, (bg, idx, extra) in enumerate(specs):
        name, gender = INDIAN_NAMES[idx % len(INDIAN_NAMES)]
        if "gender" in extra:
            gender = extra["gender"]
        phone_full = f"98490{idx:02d}{(i + 20):03d}"[:10]
        donors.append(
            {
                "id": f"D-{bg.replace('-', 'NEG').replace('+', 'POS')}-{(i % 2) + 1:02d}",
                "name": name,
                "phone_masked": mask_phone(phone_full),
                "phone_full": phone_full,
                "blood_group": bg,
                "gender": gender,
                "age": extra["age"],
                "weight_kg": extra["weight_kg"],
                "city": "Visakhapatnam",
                "city_status": "IN_CITY",
                "distance_km": round(3.0 + i * 1.4, 1),
                "eta_minutes": 15 + i * 3,
                "language": LANGUAGES[idx % len(LANGUAGES)],
                "opted_in": True,
                "donations": extra["donations"],
                "last_nsaid_at": None,
                "eligibility_lock_date": {"WHOLE_BLOOD": None, "PLATELETS": None},
                "simulation": {"answers_call": True, "willing": True},
            }
        )
    return donors


def seed_hospital_data(target_store: InMemoryDataStore | None = None, reset: bool = True) -> int:
    mem = target_store or store.mem
    if reset:
        mem.reset_hospital(DEMO_HOSPITAL_ID)

    mem.set_hospital(
        DEMO_HOSPITAL_ID,
        {
            "id": DEMO_HOSPITAL_ID,
            "name": DEMO_HOSPITAL_NAME,
            "location": "Visakhapatnam, Andhra Pradesh",
            "verified": True,
            "coordinator_code": DEMO_COORDINATOR_CODE,
        },
    )

    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    all_donors = (
        _make_demo_group_donors("B-", 0, now)
        + _make_demo_group_donors("O-", 18, now)
        + _make_other_groups_donors(now)
    )

    for d in all_donors:
        phone_full = d.pop("phone_full")
        mem.set_donor(DEMO_HOSPITAL_ID, d["id"], d, phone_full=phone_full)

    return len(all_donors)

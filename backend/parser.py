"""
Layer 1 deterministic multilingual speech/text parser (zero AI calls).
Handles native scripts + Latin transliteration for English, Hindi, Telugu, Tamil, Kannada, Marathi.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

YES_WORDS = {
    "yes", "yeah", "yep", "sure", "ok", "okay", "coming",
    "haan", "han", "ha", "हाँ", "हां",
    "avunu", "అవును",
    "aamam", "aam", "ஆமாம்", "ஆம்",
    "houdu", "ಹೌದು",
    "ho", "हो",
}

NO_WORDS = {
    "no", "nope", "not", "never", "nah",
    "nahi", "nahin", "नहीं", "नाही",
    "kaadu", "కాదు", "ledu", "లేదు",
    "illai", "இல்லை",
    "illa", "ಇಲ್ಲ",
    "naahi",
}

NSAID_KEYWORDS = (
    "aspirin", "ecosprin", "disprin", "ibuprofen", "brufen",
    "combiflam", "diclofenac", "voveran", "nsaid", "aceclofenac", "naproxen",
)

PARACETAMOL_ONLY_KEYWORDS = ("paracetamol", "dolo", "crocin", "calpol")

RELOCATED_HINTS = (
    "shifted", "moved", "relocated", "not in", "outside", "hyderabad",
    "bangalore", "bengaluru", "chennai", "mumbai", "delhi", "pune",
    "వెళ్ళాను", "మారాను", "शिफ्ट", "चला गया",
)

FEVER_WORDS = ("fever", "bukhar", "बुखार", "జ్వరం", "jwaram", "காய்ச்சல்", "kaichal", "ಜ್ವರ", "ताप")


def _detect_yes_no(text_lower: str) -> Optional[bool]:
    tokens = set(re.findall(r"[\w\u0900-\u0D7F]+", text_lower))
    has_yes = bool(tokens & YES_WORDS)
    has_no = bool(tokens & NO_WORDS)
    if has_no and not has_yes:
        return False
    if has_yes and not has_no:
        return True
    if has_no:
        return False
    return None


def _extract_number(text_lower: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,3})\b", text_lower)
    if m:
        return int(m.group(1))
    word_map = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twenty": 20, "thirty": 30,
        "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60,
        "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5,
    }
    for w, val in word_map.items():
        if re.search(rf"\b{w}\b", text_lower):
            return val
    return None


def parse_donor_utterance(text: str, current_question: str = "") -> Dict[str, Any]:
    """
    Extract structured fields from a donor's utterance using deterministic rules.
    Returns only fields that could be confidently parsed.
    """
    raw = (text or "").strip()
    lower = raw.lower()
    out: Dict[str, Any] = {}

    if not raw:
        return out

    yn = _detect_yes_no(lower)
    num = _extract_number(lower)

    # Relocation check
    if any(h in lower for h in RELOCATED_HINTS):
        out["in_city"] = False
        city_match = re.search(r"(?:to|in)\s+([A-Z][a-zA-Z]+)", raw)
        if city_match:
            out["relocated_to"] = city_match.group(1)
        elif "hyderabad" in lower:
            out["relocated_to"] = "Hyderabad"
        elif "bangalore" in lower or "bengaluru" in lower:
            out["relocated_to"] = "Bengaluru"
        elif "chennai" in lower:
            out["relocated_to"] = "Chennai"

    # Relative date / donation extraction ("3 weeks ago", "3 వారాల క్రితం", "last month", "yesterday")
    week_match = re.search(r"(\d+)\s*(?:week|weeks|hafta|hafte|వారాల|వారాలు|सप्ताह)", lower)
    month_match = re.search(r"(\d+)\s*(?:month|months|mahine|mahina|నెలల|महीने)", lower)
    day_match = re.search(r"(\d+)\s*(?:day|days|din|రోజుల|நாட்கள்|दिन)", lower)

    if week_match:
        out["last_donation_days_ago"] = int(week_match.group(1)) * 7
    elif "last month" in lower or "pichle mahine" in lower:
        out["last_donation_days_ago"] = 30
    elif month_match:
        out["last_donation_days_ago"] = int(month_match.group(1)) * 30
    elif "yesterday" in lower or "kal" in lower:
        if current_question == "nsaid_check" or any(k in lower for k in NSAID_KEYWORDS):
            out["nsaid_hours_ago"] = 24
        else:
            out["last_donation_days_ago"] = 1
    elif day_match and current_question in ("last_wb", "last_sdp", "sdp_intervals"):
        out["last_donation_days_ago"] = int(day_match.group(1))

    if "రక్తదానం" in raw or "whole blood" in lower or "रक्तदान" in raw:
        out.setdefault("last_donation_type", "WHOLE_BLOOD")
    elif "platelet" in lower or "sdp" in lower or "apheresis" in lower:
        out.setdefault("last_donation_type", "PLATELETS")

    # ETA extraction
    eta_match = re.search(r"(\d+)\s*(?:min|mins|minute|minutes|మినిట్|मिनट)", lower)
    if eta_match:
        out["eta_minutes"] = int(eta_match.group(1))
        if "in_city" not in out:
            out["in_city"] = True

    # Fever extraction (e.g. "காய்ச்சல் இல்லை" -> fever: False)
    if any(fw in lower for fw in FEVER_WORDS):
        if yn is False:
            out["fever"] = False
        elif yn is True:
            out["fever"] = True

    # NSAID extraction ("Yesterday I took a Dolo and aspirin" -> nsaid_72h: True)
    if any(k in lower for k in NSAID_KEYWORDS):
        out["nsaid_72h"] = True
    elif any(k in lower for k in PARACETAMOL_ONLY_KEYWORDS) and not any(k in lower for k in NSAID_KEYWORDS):
        out["took_paracetamol_only"] = True
        out["nsaid_72h"] = False

    # Context-specific fallback based on current_question
    if current_question == "in_city" and "in_city" not in out and yn is not None:
        out["in_city"] = yn
    elif current_question == "age" and num is not None:
        out["age"] = num
    elif current_question == "weight_kg" and num is not None:
        out["weight_kg"] = num
    elif current_question == "last_wb" and "last_donation_days_ago" not in out:
        if yn is False or "never" in lower:
            out["last_wb_days_ago"] = 999
    elif current_question == "last_sdp" and "last_donation_days_ago" not in out:
        if yn is False:
            out["last_sdp_days_ago"] = 999
    elif current_question == "sdp_intervals" and "last_donation_days_ago" not in out:
        if yn is False:
            out["last_sdp_days_ago"] = 999
            out["last_wb_days_ago"] = 999
    elif current_question == "nsaid_check" and "nsaid_72h" not in out and yn is not None:
        out["nsaid_72h"] = yn
    elif current_question == "health_lifestyle":
        if "fever" not in out and yn is False:
            out["fever"] = False
            out["alcohol_24h"] = False
            out["fasting"] = False
        elif yn is True and "fever" not in out:
            out["fever"] = True
    elif current_question == "eta_minutes" and "eta_minutes" not in out and num is not None:
        out["eta_minutes"] = num
    elif current_question == "donor_confirmed" and yn is not None:
        out["donor_confirmed"] = yn

    return out


def parse_voice_requisition(text: str) -> Dict[str, Any]:
    """
    Deterministic parser for coordinator voice requisition, e.g.:
    'two units B negative platelets within two hours'
    """
    lower = (text or "").lower()
    out: Dict[str, Any] = {}

    # Component
    if "platelet" in lower or "sdp" in lower:
        out["component"] = "PLATELETS"
    elif "whole blood" in lower or "blood" in lower:
        out["component"] = "WHOLE_BLOOD"

    # Blood group
    bg_patterns = [
        (r"\bab\s*negative\b|\bab-\b", "AB-"),
        (r"\bab\s*positive\b|\bab\+\b", "AB+"),
        (r"\bo\s*negative\b|\bo-\b", "O-"),
        (r"\bo\s*positive\b|\bo\+\b", "O+"),
        (r"\ba\s*negative\b|\ba-\b", "A-"),
        (r"\ba\s*positive\b|\ba\+\b", "A+"),
        (r"\bb\s*negative\b|\bb-\b", "B-"),
        (r"\bb\s*positive\b|\bb\+\b", "B+"),
    ]
    for pat, bg in bg_patterns:
        if re.search(pat, lower):
            out["blood_group"] = bg
            break

    # Units needed (1-5)
    units_words = {"one": 1, "1": 1, "two": 2, "2": 2, "three": 3, "3": 3, "four": 4, "4": 4, "five": 5, "5": 5}
    for w, n in units_words.items():
        if re.search(rf"\b{w}\s*units?\b", lower):
            out["units_needed"] = n
            break

    # Travel window (1 hr or 2 hrs)
    if re.search(r"\b(2|two)\s*(hours?|hrs?)\b|\b120\s*min", lower):
        out["travel_window_minutes"] = 120
    elif re.search(r"\b(1|one)\s*(hour|hr)\b|\b60\s*min", lower):
        out["travel_window_minutes"] = 60

    return out

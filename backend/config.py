"""
NBTC Pre-Screening Thresholds & Clinical Configuration.

IMPORTANT: The hospital's registered Medical Officer MUST confirm all
thresholds below against the December 2024 NBTC (National Blood Transfusion
Council) guidelines before clinical use.
"""

import os

# Whole Blood (WB) thresholds
WB_MIN_AGE = 18
WB_MAX_AGE = 65
WB_MAX_AGE_FIRST_TIME = 60
WB_MIN_WEIGHT_KG = 45  # 350 ml collection floor; 450 ml (>55 kg) decided on-site
WB_GAP_MALE_DAYS = 90
WB_GAP_FEMALE_DAYS = 120
WB_MIN_DAYS_AFTER_APHERESIS = 7

# General lifestyle / pre-donation thresholds
ALCOHOL_FREE_HOURS = 24

# Platelets / Single Donor Platelet (SDP) Apheresis thresholds
SDP_MIN_AGE = 18
SDP_MAX_AGE = 60
SDP_MIN_WEIGHT_KG = 50
SDP_MIN_HOURS_BETWEEN_APHERESIS = 48
SDP_MAX_APHERESIS_PER_7_DAYS = 2
SDP_MIN_DAYS_AFTER_WHOLE_BLOOD = 28
NSAID_FREE_HOURS = 72

# Wave & Pre-Alert settings
PRE_ALERT_DELAY_SECONDS = int(os.getenv("PRE_ALERT_DELAY_SECONDS", "10"))
WAVE_MIN_DONORS = 8
WAVE_MAX_DONORS = 10
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")

# Demo Hospital Credentials (mock verification for prototype)
DEMO_HOSPITAL_ID = "APOLLO-VSKP-001"
DEMO_HOSPITAL_NAME = "Apollo Hospital Blood Bank, Visakhapatnam"
DEMO_COORDINATOR_CODE = "DEMO-2026"

# Mandatory clinical boundary strings
MEDICAL_CLEARANCE_BANNER = (
    "Final medical clearance is done on-site by the hospital's registered Medical Officer."
)

NOT_ASSESSED_BY_DESK = [
    "hemoglobin",
    "pulse",
    "blood pressure",
    "pregnancy or recent childbirth",
    "recent surgery",
    "vaccinations",
    "malaria or other infections",
    "long-term medicines",
    "tattoos",
    "recent travel",
    "whether red cells were fully returned at a previous apheresis",
]

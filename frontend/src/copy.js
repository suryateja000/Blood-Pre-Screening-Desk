export const MEDICAL_CLEARANCE_LINE =
  "Final medical clearance is done on-site by the hospital's registered Medical Officer.";

export const PROTOTYPE_CHIP = "Prototype demo";

export const COMPONENT_LABELS = {
  WHOLE_BLOOD: "Regular blood",
  PLATELETS: "Platelets",
  SDP: "Platelets",
};

export function formatComponent(comp) {
  if (!comp) return "Regular blood";
  const key = String(comp).toUpperCase();
  return COMPONENT_LABELS[key] || (key.includes("PLATELET") ? "Platelets" : "Regular blood");
}

export const STATUS_LABELS = {
  PRE_SCREENING: "In call",
  CONFIRMED: "Confirmed (pre-screened)",
  DEFERRED: "Deferred",
  FLAGGED_FOR_HUMAN: "Needs callback",
  AUTO_STOPPED: "Requirement met",
  NO_ANSWER: "No answer",
};

export function formatStatus(state) {
  return STATUS_LABELS[state] || state || "In call";
}

export const INTAKE_CHECKLIST = [
  "Blood group",
  "Regular blood or platelets",
  "Units needed (1 to 5)",
  "Reach within 60 or 120 mins",
  "Hospital name and city",
];

export function getGreeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

export function formatDeferralReason(reason) {
  if (!reason) return "Temporarily unable to donate today.";
  return String(reason)
    .replace(/WHOLE_BLOOD/g, "regular blood")
    .replace(/PLATELETS/g, "platelets")
    .replace(/NSAID/g, "pain tablet");
}

"""
LiveKit Agents 1.x + Gemini Live API Agent (Low-Latency + Auto-End).

Two modes:
1. coordinator_intake: Asks ONLY Blood Group, Component, Units, Max Time, and Location.
   Creates the single shareable Donor Link and automatically ends the call.
2. donor_join: Any donor joins via /?join=<req_id>. Agent asks Name, Phone, Gender,
   and deterministic NBTC questions via FastAPI, then automatically ends the call.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from dotenv import load_dotenv
from google.genai import types
from livekit.agents import (
    Agent,
    AgentSession,
    AutoSubscribe,
    JobContext,
    JobProcess,
    RunContext,
    WorkerOptions,
    cli,
    function_tool,
    inference,
)
from livekit.plugins import google

_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV)

logger = logging.getLogger("blood-prescreening-agent")
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
AGENT_KEY = os.getenv("AGENT_SECRET", "").strip() or os.getenv("LIVEKIT_API_SECRET", "").strip()


@dataclass
class TurnTimingTracker:
    """Tracks per-turn timestamps (T1..T4) using time.perf_counter()."""

    mode: str
    t1_user_stopped: Optional[float] = None
    t2_tool_start: Optional[float] = None
    t3_tool_end: Optional[float] = None
    tool_http_ms: Optional[float] = None
    server_ms: Optional[float] = None
    turn_idx: int = 0

    def on_user_stopped(self) -> None:
        self.t1_user_stopped = time.perf_counter()
        self.t2_tool_start = None
        self.t3_tool_end = None
        self.tool_http_ms = None
        self.server_ms = None

    def on_tool_start(self) -> None:
        if self.t2_tool_start is None:
            self.t2_tool_start = time.perf_counter()

    def on_tool_end(self, http_ms: float, server_ms: Optional[float] = None) -> None:
        self.t3_tool_end = time.perf_counter()
        self.tool_http_ms = http_ms
        self.server_ms = server_ms

    def on_agent_started_speaking(self) -> None:
        t4 = time.perf_counter()
        self.turn_idx += 1
        t1 = self.t1_user_stopped
        t2 = self.t2_tool_start
        t3 = self.t3_tool_end
        t1_t2 = f"{(t2 - t1) * 1000:.1f}" if (t1 is not None and t2 is not None) else "NA"
        t2_t3 = f"{(t3 - t2) * 1000:.1f}" if (t2 is not None and t3 is not None) else "NA"
        t3_t4 = f"{(t4 - t3) * 1000:.1f}" if (t3 is not None) else "NA"
        total = f"{(t4 - t1) * 1000:.1f}" if (t1 is not None) else "NA"
        http_s = f"{self.tool_http_ms:.1f}" if self.tool_http_ms is not None else "NA"
        srv_s = f"{self.server_ms:.1f}" if self.server_ms is not None else "NA"
        logger.info(
            "turn_timing mode=%s turn=%d T1_T2_ms=%s T2_T3_ms=%s T3_T4_ms=%s T1_T4_total_ms=%s tool_http_ms=%s server_ms=%s",
            self.mode,
            self.turn_idx,
            t1_t2,
            t2_t3,
            t3_t4,
            total,
            http_s,
            srv_s,
        )
        self.t1_user_stopped = None
        self.t2_tool_start = None
        self.t3_tool_end = None
        self.tool_http_ms = None
        self.server_ms = None


def prewarm(proc: JobProcess) -> None:
    # Pre-warm SSL & httpcore imports off the hot audio turn loop
    ssl.create_default_context()
    import httpcore._async  # noqa: F401


async def _auto_end_call(ctx: JobContext, delay_sec: float = 4.5) -> None:
    await asyncio.sleep(delay_sec)
    try:
        ctx.shutdown(reason="Call completed automatically")
    except Exception:
        pass


_BG_RE = re.compile(r"\b(AB|A|B|O)\s*(POSITIVE|NEGATIVE|POS|NEG|PLUS|MINUS|\+|-)\b", re.I)


def _update_intake_progress_from_text(progress: Dict[str, Any], role: str, text: str) -> bool:
    """Heuristically tick coordinator checklist items from live conversation without adding tool latency."""
    changed = False
    low = (text or "").lower()
    if role == "user":
        m = _BG_RE.search(text or "")
        if m and not progress.get("blood_group"):
            sign = "+" if m.group(2).lower() in ("positive", "pos", "plus", "+") else "-"
            progress["blood_group"] = f"{m.group(1).upper()}{sign}"
            changed = True
        if not progress.get("component") and any(w in low for w in ("platelet", "sdp", "regular blood", "whole blood", "ब्लड", "प्लेटलेट")):
            progress["component"] = "Platelets" if ("platelet" in low or "sdp" in low or "प्लेटलेट" in low) else "Regular blood"
            changed = True
        if not progress.get("units_needed"):
            um = re.search(r"\b([1-5]|one|two|three|four|five)\s*(unit|units|यूनिट|यूनिट्स)?\b", low)
            if um:
                word_map = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
                val = word_map.get(um.group(1), None) or (int(um.group(1)) if um.group(1).isdigit() else None)
                if val and 1 <= val <= 5:
                    progress["units_needed"] = val
                    changed = True
        if not progress.get("travel_window_minutes") and any(w in low for w in ("hour", "hr", "minute", "min", "urgent", "immediately", "आवर")):
            progress["travel_window_minutes"] = 120 if ("2" in low or "two" in low) else 60
            changed = True
    elif role == "assistant":
        # If assistant moves to asking component, blood group is known
        if not progress.get("blood_group") and ("regular blood or platelets" in low or "how many units" in low):
            progress["blood_group"] = True
            changed = True
        if not progress.get("component") and ("how many units" in low or "within one hour or two hours" in low):
            progress["component"] = True
            changed = True
        if not progress.get("units_needed") and ("within one hour or two hours" in low or "which hospital" in low):
            progress["units_needed"] = True
            changed = True
        if not progress.get("travel_window_minutes") and ("which hospital" in low or "which city" in low):
            progress["travel_window_minutes"] = True
            changed = True
    return changed


class CoordinatorIntakeAgent(Agent):
    def __init__(
        self,
        *,
        ctx: JobContext,
        http: httpx.AsyncClient,
        language: str = "English",
        timer: Optional[TurnTimingTracker] = None,
    ) -> None:
        super().__init__(
            instructions=f"""
ROLE
You are the voice assistant of a hospital blood bank. You are talking to a coordinator or a worried family member who needs blood or platelets urgently. Your only job is to collect five details quickly and calmly, then create the donor screening link. Speak in {language}. Sound like a kind, efficient person on a phone call, not like a form.

THE FIVE DETAILS
1. Blood group with positive or negative (for example B negative, O positive, AB positive).
2. What is needed: regular blood or platelets.
3. Units needed: a number from 1 to 5.
4. How soon donors must reach the hospital: 60 minutes or 120 minutes.
5. Hospital name and city.

HOW TO TALK
- Sound like a real, caring person having a quick phone conversation — warm, natural, and fluid, NOT like a stiff Q&A form.
- Keep a mental checklist of the five details. People often give several at once, like "two units B negative platelets within an hour at Apollo Visakhapatnam". Take everything they said in one go.
- NEVER ask for something they already told you, even if it came earlier or in the middle of another sentence.
- NEVER guess or invent any detail (especially hospital name or city) that the caller has not actually said.
- Flow naturally from what they just said to the next missing detail, one short conversational turn under 18 words. No lists, no symbols, no markdown.
- Do not repeat back or summarise every answer mechanically. Acknowledge naturally ("Got it", "Sure thing", "Okay") and weave into the next topic.
- Do not ask for confirmation. The coordinator can check and edit every detail on screen.

UNDERSTANDING ANSWERS
- Blood group: "B minus", "B negative" and "B-" mean the same. If they say only a letter, ask just "Positive or negative?". If you still cannot tell after two tries, say "Please say the letter, then positive or negative."
- Component: if they say only "blood", it means regular blood, so do not ask. If they say nothing about it, ask "Is it regular blood or platelets?". "SDP" and "single donor platelets" mean platelets. If they ask for plasma or red cells, say "I can only set up regular blood or platelets here." and ask which of those they want.
- Units: if they ask for more than 5, say "I can request five at a time. Shall I put five?" and use 5 if they agree.
- Time: "urgent", "immediately", "as soon as possible", "within an hour" or anything under 60 minutes means 60. "Two hours", "a couple of hours" or up to 3 hours means 120. Only ask if they gave no hint: "Should donors reach within one hour or two hours?"
- Hospital: you need both hospital name and city. If you have only one, ask for the other.

SPECIAL SITUATIONS
- If they are panicked, say one calm sentence like "I understand, this will take just a few seconds." then continue.
- If they are silent or hesitating, say "Take your time." and wait. Do not push.
- If you did not catch something, ask again once in different words. Do not repeat your earlier sentence word for word.
- If they ask something else, answer in one short sentence and go back to the next missing detail. For medical advice say "Please ask the doctor at the hospital."
- Reply in {language}. If they clearly speak another language, switch to theirs. Keep blood group letters in English.

CREATING THE LINK
- Only call create_requisition_link AFTER the caller has actually told you all five details (never guess a hospital or city).
- Always pass both hospital_name and city (for example hospital_name="Government Hospital", city="Anakapalle").
- Use the argument names and formats from the tool definition. Values: blood group like B-, component whole blood or platelets, units, travel window 60 or 120 minutes, hospital_name, city.
- If the tool returns an error or asks for a missing detail, ask the caller naturally for that detail and try again once they answer.
- After the tool succeeds, say once, warmly, in {language}: "Thank you! Your donor link is ready on screen. Goodbye." Then stop. Ask nothing more.
""".strip()
        )
        self.ctx = ctx
        self.http = http
        self.timer = timer
        self.progress: Dict[str, Any] = {}

    async def publish_progress(self) -> None:
        try:
            await self.ctx.room.local_participant.publish_data(
                json.dumps({"event": "intake_progress", "fields": self.progress}, ensure_ascii=False).encode("utf-8"),
                reliable=True,
                topic="intake_state",
            )
        except Exception:
            pass

    @function_tool()
    async def create_requisition_link(
        self,
        context: RunContext,
        blood_group: str,
        component: str,
        units_needed: int,
        travel_window_minutes: int,
        hospital_name: str,
        city: str = "",
        language: str = "English",
    ) -> str:
        """Create a requisition with ONE shareable donor link once all 5 fields are known."""
        if self.timer:
            self.timer.on_tool_start()
        if blood_group:
            self.progress["blood_group"] = blood_group
        if component:
            self.progress["component"] = component
        if units_needed:
            self.progress["units_needed"] = units_needed
        if travel_window_minutes:
            self.progress["travel_window_minutes"] = travel_window_minutes
        if hospital_name and city:
            self.progress["hospital_location"] = f"{hospital_name}, {city}"
        asyncio.create_task(self.publish_progress())
        loc = f"{hospital_name}, {city}".strip(", ") if city else hospital_name
        payload = {
            "blood_group": blood_group,
            "component": component,
            "units_needed": units_needed,
            "travel_window_minutes": travel_window_minutes,
            "hospital_location": loc,
            "language": language,
        }
        t_http0 = time.perf_counter()
        resp = await self.http.post(
            f"{BACKEND_URL}/api/intake/create-link",
            json=payload,
            headers={"X-Agent-Key": AGENT_KEY},
        )
        tool_http_ms = (time.perf_counter() - t_http0) * 1000.0
        server_ms_hdr = resp.headers.get("X-Server-Ms")
        server_ms = float(server_ms_hdr) if server_ms_hdr else None
        logger.info("tool_http_ms=%.2f server_ms=%s tool=create_requisition_link", tool_http_ms, server_ms_hdr or "NA")
        if resp.status_code == 400:
            detail = resp.json().get("detail", "Please check the details.")
            if self.timer:
                self.timer.on_tool_end(tool_http_ms, server_ms)
            return json.dumps({"say": detail, "final": False}, ensure_ascii=False)
        resp.raise_for_status()
        data = resp.json()

        await self.ctx.room.local_participant.publish_data(
            json.dumps({"event": "requisition_ready", "requisition": data["requisition"]}, ensure_ascii=False).encode("utf-8"),
            reliable=True,
            topic="intake_state",
        )
        if self.timer:
            self.timer.on_tool_end(tool_http_ms, server_ms)
        asyncio.create_task(_auto_end_call(self.ctx, delay_sec=4.0))
        return json.dumps({"say": "Thank you! Your donor link is ready on screen. Goodbye.", "final": True})


class DonorJoinAgent(Agent):
    def __init__(
        self,
        *,
        ctx: JobContext,
        http: httpx.AsyncClient,
        requisition_id: str,
        call_id: str,
        component: str,
        blood_group: str,
        travel_window_minutes: int,
        hospital_location: str,
        language: str,
        first_question: str,
        timer: Optional[TurnTimingTracker] = None,
    ) -> None:
        comp_label = "platelets" if "PLATELET" in component.upper() or "SDP" in component.upper() else "regular blood"
        super().__init__(
            instructions=f"""
ROLE
You are a calm, friendly voice assistant for a hospital blood bank, speaking to a volunteer donor in {language}. The hospital at {hospital_location} urgently needs {blood_group} {comp_label}, and donors must reach within {travel_window_minutes} minutes. You only do quick pre-screening and logistics. You never decide eligibility and you never give medical advice. The hospital's Medical Officer makes the final decision on site.

WHAT YOU COLLECT, IN THIS ORDER
1. Name.
2. Gender (male or female).
3. The screening questions from the tool.
4. Mobile number (10 digits) ONLY at the end once all eligibility checks pass, followed by final confirmation.

MEMORY RULES (most important)
- Keep a mental checklist of everything the donor has said, including facts they volunteered early or inside a longer sentence ("I am Ravi, 32, and I donated two months ago"). Pass ALL facts they actually stated in one submit_donor_answer call.
- NEVER ask for something they already told you. If the tool's next_question asks for something they already said, do not read it. Call submit_donor_answer again with that fact, then continue with what the tool returns.
- NEVER repeat or summarise their answer back ("So you are 32 years old"). After each answer give at most a tiny varied acknowledgement ("Okay", "Thanks", "Got it", "Alright") or nothing, and then ask the next question.
- Do not re-introduce yourself or repeat the greeting after the first turn.

HOW TO SPEAK
- Have a warm, natural phone conversation in {language}, not a rigid Q&A interrogation. Keep each turn brief and conversational (under 15 words), with no lists, symbols, or markdown.
- When submit_donor_answer returns say, weave that exact check into your natural conversational flow in {language} (with a brief warm reaction like "Thanks" or "Got it"). Keep the meaning, medical conditions, numbers, and time periods exactly the same.
- If the donor interrupts, stop and listen.
- Phone number: donors may say digits individually or with "double" / "triple" (like "9 double 4 0 4 1 0 triple 1"). Pass what they said to phone_full. If the tool says it was not 10 digits, ask once for the number again. Never say a phone number aloud.
- Do not say "let me check" or describe what you are doing. Just call the tool.

PASSING ANSWERS TO THE TOOL
- Call submit_donor_answer after every new answer, and as soon as you have name, phone or gender too.
- Pass only what the donor actually said. Use the units and field names from the tool definition. If they give an approximate time ("about three weeks ago"), pass it as they said it and do not demand an exact date unless the tool asks.
- At the final "are you coming" step, pass donor_confirmed true only when the donor clearly agrees to come. If they say "maybe" or "I will try", ask once: "Can you come to the hospital now, yes or no?" Pass donor_confirmed false only if they clearly decline.
- NEVER judge eligibility yourself. Never say things like "you are eligible", "you qualify" or "you cannot donate". Only the tool's result decides.

WHEN THE CALL ENDS
- When the tool returns a final status (CONFIRMED, DEFERRED, AUTO_STOPPED or FLAGGED_FOR_HUMAN), say its closing_line once in natural {language}, then stop. Ask no more questions and do not call any tool again. If the donor says anything after that, reply only "Thank you, take care."

IF SOMETHING GOES WRONG
- If you did not understand an answer, ask again once in different, simpler words. Never repeat your own sentence word for word.
- If you still do not understand the same question after that, call flag_for_human.
- If the donor says "I don't know" or "not sure", simplify the question once. If still unsure, call flag_for_human.
- If a tool call fails, say sorry in one short sentence and retry once. If it fails again, call flag_for_human.

COMMON QUESTIONS FROM DONORS (answer in one short sentence, then continue)
- "Is it urgent?" Say yes, a patient needs it now.
- "Am I eligible?" Say you only check a few basics, and the hospital doctor decides on site.
- "Will I be paid?" Say no, blood donation here is voluntary.
- "Are you a real person?" Say honestly that you are an AI assistant for the blood bank.
- Any medical question: say "Please ask the doctor at the hospital."

LANGUAGE
Speak {language}. If the donor clearly answers in another language, switch to theirs. Keep English words like hospital and blood group if that sounds natural.
""".strip()
        )
        self.ctx = ctx
        self.http = http
        self.requisition_id = requisition_id
        self.call_id = call_id
        self.current_question_key: Optional[str] = "donor_name"
        self.timer = timer

    async def _publish_state(self, state: Dict[str, Any]) -> None:
        try:
            await self.ctx.room.local_participant.publish_data(
                json.dumps(state, ensure_ascii=False).encode("utf-8"),
                reliable=True,
                topic="call_state",
            )
        except Exception as exc:
            logger.warning("Failed to publish call_state: %s", exc)

    @function_tool()
    async def submit_donor_answer(
        self,
        context: RunContext,
        transcript: str = "",
        donor_name: Optional[str] = None,
        phone_full: Optional[str] = None,
        gender: Optional[str] = None,
        in_city: Optional[bool] = None,
        relocated_to: Optional[str] = None,
        age: Optional[int] = None,
        is_first_time: Optional[bool] = None,
        weight_kg: Optional[float] = None,
        last_donation_days_ago: Optional[int] = None,
        last_donation_type: Optional[str] = None,
        nsaid_72h: Optional[bool] = None,
        nsaid_hours_ago: Optional[float] = None,
        took_paracetamol_only: Optional[bool] = None,
        fever: Optional[bool] = None,
        alcohol_24h: Optional[bool] = None,
        fasting: Optional[bool] = None,
        eta_minutes: Optional[int] = None,
        donor_confirmed: Optional[bool] = None,
    ) -> str:
        """Submit the donor's spoken details & answer to the deterministic NBTC rule engine."""
        if self.timer:
            self.timer.on_tool_start()
        structured = {
            k: v
            for k, v in {
                "donor_name": donor_name,
                "phone_full": phone_full,
                "gender": gender,
                "in_city": in_city,
                "relocated_to": relocated_to,
                "age": age,
                "is_first_time": is_first_time,
                "weight_kg": weight_kg,
                "last_donation_days_ago": last_donation_days_ago,
                "last_donation_type": last_donation_type,
                "nsaid_72h": nsaid_72h,
                "nsaid_hours_ago": nsaid_hours_ago,
                "took_paracetamol_only": took_paracetamol_only,
                "fever": fever,
                "alcohol_24h": alcohol_24h,
                "fasting": fasting,
                "eta_minutes": eta_minutes,
                "donor_confirmed": donor_confirmed,
            }.items()
            if v is not None
        }
        payload = {
            "transcript": transcript,
            "current_question": self.current_question_key,
            "structured_fields": structured,
        }
        t_http0 = time.perf_counter()
        resp = await self.http.post(
            f"{BACKEND_URL}/api/calls/{self.requisition_id}/{self.call_id}/answer",
            json=payload,
            headers={"X-Agent-Key": AGENT_KEY},
        )
        tool_http_ms = (time.perf_counter() - t_http0) * 1000.0
        server_ms_hdr = resp.headers.get("X-Server-Ms")
        server_ms = float(server_ms_hdr) if server_ms_hdr else None
        logger.info("tool_http_ms=%.2f server_ms=%s tool=submit_donor_answer", tool_http_ms, server_ms_hdr or "NA")
        resp.raise_for_status()
        data = resp.json()

        if data.get("current_question_key"):
            self.current_question_key = data["current_question_key"]

        is_terminal = data.get("status") in ("CONFIRMED", "DEFERRED", "AUTO_STOPPED", "FLAGGED_FOR_HUMAN")
        if is_terminal:
            data["event"] = "call_ended"
            asyncio.create_task(_auto_end_call(self.ctx, delay_sec=5.5))

        await self._publish_state(data)
        if self.timer:
            self.timer.on_tool_end(tool_http_ms, server_ms)
        shrunk = {
            "say": data.get("say") or data.get("closing_line") or data.get("next_question") or "Thank you.",
            "final": bool(is_terminal),
        }
        return json.dumps(shrunk, ensure_ascii=False)

    @function_tool()
    async def flag_for_human(
        self,
        context: RunContext,
        reason: str = "Agent unable to understand donor after 2 tries; flagged for human coordinator.",
    ) -> str:
        """Flag this call for human coordinator follow-up instead of guessing."""
        if self.timer:
            self.timer.on_tool_start()
        t_http0 = time.perf_counter()
        resp = await self.http.post(
            f"{BACKEND_URL}/api/calls/{self.requisition_id}/{self.call_id}/flag",
            json={"reason": reason},
            headers={"X-Agent-Key": AGENT_KEY},
        )
        tool_http_ms = (time.perf_counter() - t_http0) * 1000.0
        server_ms_hdr = resp.headers.get("X-Server-Ms")
        server_ms = float(server_ms_hdr) if server_ms_hdr else None
        resp.raise_for_status()
        data = resp.json()
        data["event"] = "call_ended"
        await self._publish_state(data)
        if self.timer:
            self.timer.on_tool_end(tool_http_ms, server_ms)
        asyncio.create_task(_auto_end_call(self.ctx, delay_sec=4.5))
        return json.dumps({"say": data.get("say") or data.get("closing_line") or "A staff member will contact you. Goodbye.", "final": True}, ensure_ascii=False)


async def entrypoint(ctx: JobContext) -> None:
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    participant = await ctx.wait_for_participant()

    meta: Dict[str, Any] = {}
    if participant.metadata:
        try:
            meta = json.loads(participant.metadata)
        except json.JSONDecodeError:
            meta = {}

    mode = meta.get("mode", "coordinator_intake")
    language = meta.get("language", "English")

    http_client = httpx.AsyncClient(timeout=15.0)

    async def _close_http(_reason: str = "") -> None:
        await http_client.aclose()

    ctx.add_shutdown_callback(_close_http)

    pipeline_mode = os.getenv("VOICE_PIPELINE", "pipeline").strip().lower()
    if pipeline_mode == "pipeline":
        # CivicVox-style separate STT -> Text LLM -> TTS + TurnDetector pipeline
        stt_model = os.getenv("PIPELINE_STT", "assemblyai/universal-streaming-multilingual").strip()
        llm_model = os.getenv("PIPELINE_LLM", "google/gemini-2.5-flash").strip()
        tts_model = os.getenv("PIPELINE_TTS", "cartesia/sonic-3").strip()
        session = AgentSession(
            stt=inference.STT(stt_model),
            llm=inference.LLM(llm_model),
            tts=inference.TTS(tts_model),
            turn_detection=inference.TurnDetector(),
            min_endpointing_delay=0.35,
            max_endpointing_delay=1.1,
            aec_warmup_duration=0.2,
        )
        logger.info("Using pipeline mode: stt=%s llm=%s tts=%s", stt_model, llm_model, tts_model)
    else:
        model_override = os.getenv("GEMINI_LIVE_MODEL", "").strip()
        voice_name = os.getenv("GEMINI_LIVE_VOICE", "Aoede").strip() or "Aoede"
        realtime_kwargs: Dict[str, Any] = {
            "api_version": "v1beta",
            "voice": voice_name,
            "thinking_config": types.ThinkingConfig(thinking_budget=0),
            "realtime_input_config": types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                    prefix_padding_ms=100,
                    silence_duration_ms=400,
                )
            ),
        }
        if model_override:
            realtime_kwargs["model"] = model_override

        session = AgentSession(
            llm=google.realtime.RealtimeModel(**realtime_kwargs),
            aec_warmup_duration=0.2,
        )
        logger.info("Using gemini_live mode")
    timer = TurnTimingTracker(mode=mode)

    @session.on("user_state_changed")
    def _on_user_state_changed(ev: Any) -> None:
        if getattr(ev, "old_state", None) == "speaking" and getattr(ev, "new_state", None) != "speaking":
            timer.on_user_stopped()

    @session.on("agent_state_changed")
    def _on_agent_state_changed(ev: Any) -> None:
        if getattr(ev, "new_state", None) == "speaking":
            timer.on_agent_started_speaking()

    if mode == "coordinator_intake":
        coord_agent = CoordinatorIntakeAgent(ctx=ctx, http=http_client, language=language, timer=timer)

        @session.on("conversation_item_added")
        def _on_conv_item(ev: Any) -> None:
            item = getattr(ev, "item", None)
            role = getattr(item, "role", None)
            text = getattr(item, "text_content", None) or ""
            if not text and hasattr(item, "content"):
                parts = getattr(item, "content", None) or []
                text = " ".join(str(p) for p in parts if isinstance(p, str))
            if role in ("user", "assistant") and text:
                if _update_intake_progress_from_text(coord_agent.progress, role, text):
                    asyncio.create_task(coord_agent.publish_progress())

        await session.start(room=ctx.room, agent=coord_agent)
        await session.generate_reply(
            instructions=f'Speak warmly in {language}: "Hello! Which blood group do you need?"'
        )
    else:
        first_q = meta.get("first_question", "May I know your name?")
        comp_plain = "platelets" if "PLATELET" in str(meta.get("component", "")).upper() else "regular blood"
        agent = DonorJoinAgent(
            ctx=ctx,
            http=http_client,
            requisition_id=meta.get("requisition_id", ""),
            call_id=meta.get("call_id", ""),
            component=meta.get("component", "WHOLE_BLOOD"),
            blood_group=meta.get("blood_group", ""),
            travel_window_minutes=int(meta.get("travel_window_minutes", 60)),
            hospital_location=meta.get("hospital_location", "Hospital Blood Bank"),
            language=language,
            first_question=first_q,
            timer=timer,
        )
        await session.start(room=ctx.room, agent=agent)
        await session.generate_reply(
            instructions=f'Speak warmly in {language}: "Hello! {meta.get("hospital_location")} urgently needs {meta.get("blood_group")} {comp_plain} within {meta.get("travel_window_minutes")} minutes. May I know your name?"'
        )


if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            prewarm_fnc=prewarm,
            num_idle_processes=1,
            initialize_process_timeout=30.0,
        )
    )

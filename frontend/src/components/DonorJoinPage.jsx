import React, { useEffect, useRef, useState } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useDataChannel,
  useLocalParticipant,
  useVoiceAssistant,
} from "@livekit/components-react";
import { CheckCircle2, MapPin, Mic, MicOff, PhoneCall, PhoneOff, RefreshCw } from "lucide-react";
import { api } from "../api";
import { formatComponent } from "../copy";
import VoiceOrb from "./VoiceOrb";

const LANGUAGES = ["English", "Hindi", "Telugu", "Tamil", "Kannada", "Marathi"];

function DonorLiveInner({ clickStartedAt, callState, onCallState, onDisconnect }) {
  const { state: agentState, audioTrack } = useVoiceAssistant();
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const loggedFirstAudio = useRef(false);

  useEffect(() => {
    if (!loggedFirstAudio.current && clickStartedAt && (audioTrack || agentState === "speaking")) {
      loggedFirstAudio.current = true;
      const ms = Math.round(performance.now() - clickStartedAt);
      console.log(`start_click_to_first_audio_ms=${ms}`);
    }
  }, [audioTrack, agentState, clickStartedAt]);

  useDataChannel("call_state", (msg) => {
    try {
      const parsed = JSON.parse(new TextDecoder().decode(msg.payload));
      onCallState(parsed);
      if (parsed.event === "call_ended") {
        setTimeout(() => onDisconnect(), 5500);
      }
    } catch {
      // ignore
    }
  });

  const stepIndex = callState?.step_index || 1;
  const stepTotal = callState?.step_total || 11;

  return (
    <div className="space-y-6 py-2">
      {/* Progress Dots */}
      <div className="space-y-2 text-center">
        <div className="text-xs font-medium text-forest-800">
          Question {stepIndex} of {stepTotal}
        </div>
        <div className="flex items-center justify-center gap-1.5" aria-hidden="true">
          {Array.from({ length: stepTotal }).map((_, i) => (
            <span
              key={i}
              className={`h-1.5 rounded-full transition-all ${
                i + 1 <= stepIndex ? "w-4 bg-forest-800" : "w-1.5 bg-sage-100"
              }`}
            />
          ))}
        </div>
      </div>

      <VoiceOrb agentState={agentState} audioTrack={audioTrack} size="lg" dark={false} />

      <div className="flex justify-center gap-3 pt-2">
        <button
          type="button"
          onClick={() => localParticipant?.setMicrophoneEnabled(!isMicrophoneEnabled)}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-full bg-white border border-sage-100 text-sm font-medium text-ink-900 hover:bg-cream-100"
        >
          {isMicrophoneEnabled ? <Mic className="w-4 h-4 text-mint-700" /> : <MicOff className="w-4 h-4 text-red-500" />}
          {isMicrophoneEnabled ? "Mute" : "Unmute"}
        </button>
        <button
          type="button"
          onClick={onDisconnect}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-red-500 hover:opacity-90 text-white text-sm font-medium"
        >
          <PhoneOff className="w-4 h-4" /> End call
        </button>
      </div>
      <RoomAudioRenderer />
    </div>
  );
}

export default function DonorJoinPage({ reqId }) {
  const [info, setInfo] = useState(null);
  const [language, setLanguage] = useState("English");
  const [lkSession, setLkSession] = useState(null);
  const [callState, setCallState] = useState(null);
  const [error, setError] = useState("");
  const [micBlocked, setMicBlocked] = useState(false);
  const [starting, setStarting] = useState(false);
  const [clickStartedAt, setClickStartedAt] = useState(null);

  useEffect(() => {
    api
      .getPublicJoinInfo(reqId)
      .then(setInfo)
      .catch((err) => setError(err.message || "This donation link was not found or has expired."));
  }, [reqId]);

  async function handleStart() {
    setClickStartedAt(performance.now());
    setStarting(true);
    setError("");
    setMicBlocked(false);
    try {
      // A7: Fetch LiveKit token and request microphone permission in parallel
      const [tok, stream] = await Promise.all([
        api.startPublicDonorJoin(reqId, language),
        navigator.mediaDevices.getUserMedia({ audio: true }),
      ]);
      // Stop the pre-check stream tracks immediately so LiveKitRoom acquires cleanly
      stream.getTracks().forEach((t) => t.stop());
      setLkSession(tok);
    } catch (err) {
      if (err?.name === "NotAllowedError" || err?.name === "PermissionDeniedError") {
        setMicBlocked(true);
        setError("Microphone access is needed for the voice check. Please allow microphone permission in your browser and try again.");
      } else {
        setError(err?.message || "Could not connect to the voice assistant. Please try again.");
      }
    } finally {
      setStarting(false);
    }
  }

  const isFilled = info?.status === "REQUIREMENT_FILLED";
  const mapsUrl = info
    ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(info.hospital_location)}`
    : "";

  return (
    <div className="min-h-screen bg-forest-950 flex flex-col justify-center items-center px-4 py-6">
      <div className="w-full max-w-[420px] bg-sand-50 text-ink-900 rounded-[24px] shadow-2xl p-6 space-y-5">
        <div className="flex items-center justify-between">
          <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-sage-100 text-forest-900">
            USaveBlood · Donor Pre-Screening
          </span>
          <span className="text-xs font-mono text-forest-800">{info?.requisition_number}</span>
        </div>

        {error && (
          <div className="p-4 rounded-2xl bg-red-500/10 border border-red-500/30 text-sm text-ink-900 space-y-3">
            <div className="font-medium text-red-500">{micBlocked ? "Microphone blocked" : "Connection issue"}</div>
            <p className="text-xs text-ink-900/80">{error}</p>
            <button
              type="button"
              onClick={handleStart}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-xs font-medium"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Try again
            </button>
          </div>
        )}

        {info && (
          <>
            <div className="space-y-1.5">
              <div className="text-xs font-semibold uppercase tracking-wider text-forest-700">
                Urgent blood support
              </div>
              <h1 className="text-xl font-semibold text-ink-900 leading-snug">{info.hospital_location}</h1>
              <div className="flex flex-wrap gap-2 pt-1">
                <span className="px-3 py-1 rounded-full bg-forest-900 text-cream-100 text-xs font-semibold">
                  {info.blood_group} · {formatComponent(info.component)}
                </span>
                <span className="px-3 py-1 rounded-full bg-sage-100 text-ink-900 text-xs font-medium">
                  Reach within {info.travel_window_minutes} mins
                </span>
              </div>
            </div>

            {isFilled && !lkSession && !callState?.closing_line && (
              <div className="p-4 rounded-2xl bg-mint-400/20 border border-mint-700/30 text-sm text-ink-900 space-y-2">
                <div className="font-semibold text-mint-700">Requirement filled</div>
                <p className="text-xs">
                  We already have enough donors for this request. Thank you for offering to help.
                </p>
              </div>
            )}

            {!isFilled && !lkSession && !callState?.closing_line && (
              <div className="space-y-4 pt-1">
                <div>
                  <label htmlFor="donor-lang" className="block text-xs font-medium text-forest-800 mb-1.5">
                    Choose your language
                  </label>
                  <select
                    id="donor-lang"
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="w-full px-3.5 py-2.5 border border-sage-100 rounded-xl text-sm bg-white text-ink-900"
                  >
                    {LANGUAGES.map((l) => (
                      <option key={l} value={l}>{l}</option>
                    ))}
                  </select>
                </div>

                <button
                  type="button"
                  onClick={handleStart}
                  disabled={starting}
                  className="w-full py-3.5 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-base font-semibold inline-flex items-center justify-center gap-2 shadow-lg shadow-orange-500/25 disabled:opacity-50 transition-colors"
                >
                  <PhoneCall className="w-5 h-5" />
                  {starting ? "Connecting..." : "Start voice check"}
                </button>
              </div>
            )}

            {lkSession && (
              <LiveKitRoom
                token={lkSession.token}
                serverUrl={lkSession.url}
                connect={true}
                audio={true}
                video={false}
                onDisconnected={() => setLkSession(null)}
                onError={(err) => setError(err?.message || "Connection lost. Please try again.")}
              >
                <DonorLiveInner
                  clickStartedAt={clickStartedAt}
                  callState={callState}
                  onCallState={setCallState}
                  onDisconnect={() => setLkSession(null)}
                />
              </LiveKitRoom>
            )}

            {callState?.closing_line && (
              <div
                className={`p-4 rounded-2xl border text-sm space-y-3 ${
                  callState.status === "CONFIRMED"
                    ? "bg-mint-400/20 border-mint-700/30 text-ink-900"
                    : "bg-sage-100/70 border-sage-100 text-ink-900"
                }`}
              >
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-mint-700">
                  <CheckCircle2 className="w-4 h-4" />
                  {callState.status === "CONFIRMED"
                    ? "Confirmed (pre-screened)"
                    : callState.status === "FLAGGED_FOR_HUMAN"
                    ? "Callback scheduled"
                    : callState.status === "AUTO_STOPPED"
                    ? "Requirement filled"
                    : "Deferred today"}
                </div>
                <p className="text-sm leading-relaxed">{callState.closing_line}</p>

                {callState.status === "CONFIRMED" && (
                  <a
                    href={mapsUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center justify-center gap-2 w-full py-2.5 rounded-full bg-forest-900 hover:bg-forest-800 text-cream-100 text-xs font-semibold"
                  >
                    <MapPin className="w-4 h-4" /> Get directions
                  </a>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

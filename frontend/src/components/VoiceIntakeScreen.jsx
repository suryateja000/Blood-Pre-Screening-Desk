import React, { useEffect, useRef, useState } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useDataChannel,
  useLocalParticipant,
  useVoiceAssistant,
} from "@livekit/components-react";
import { QRCodeSVG } from "qrcode.react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Copy,
  Edit3,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Share2,
} from "lucide-react";
import { api } from "../api";
import { INTAKE_CHECKLIST, formatComponent } from "../copy";
import VoiceOrb from "./VoiceOrb";

const LANGUAGES = ["English", "Hindi", "Telugu", "Tamil", "Kannada", "Marathi"];
const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];

function IntakeCallInner({ clickStartedAt, onProgress, onRequisitionReady, onDisconnect }) {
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

  useDataChannel("intake_state", (msg) => {
    try {
      const parsed = JSON.parse(new TextDecoder().decode(msg.payload));
      if (parsed.event === "intake_progress" && parsed.fields) {
        onProgress(parsed.fields);
      }
      if (parsed.event === "requisition_ready" && parsed.requisition) {
        onRequisitionReady(parsed.requisition);
      }
    } catch {
      // ignore
    }
  });

  return (
    <div className="space-y-5 p-6 bg-forest-900 rounded-2xl text-cream-100">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-2 text-xs font-medium text-mint-400">
          <span className="h-2.5 w-2.5 rounded-full bg-mint-400 animate-pulse" />
          Live voice intake · ends automatically when complete
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => localParticipant?.setMicrophoneEnabled(!isMicrophoneEnabled)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-forest-800 border border-forest-700 text-xs font-medium text-cream-100"
          >
            {isMicrophoneEnabled ? <Mic className="w-3.5 h-3.5 text-mint-400" /> : <MicOff className="w-3.5 h-3.5 text-red-500" />}
            {isMicrophoneEnabled ? "Mute" : "Unmute"}
          </button>
          <button
            type="button"
            onClick={onDisconnect}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-red-500 text-white text-xs font-medium"
          >
            <PhoneOff className="w-3.5 h-3.5" /> End now
          </button>
        </div>
      </div>

      <VoiceOrb agentState={agentState} audioTrack={audioTrack} size="md" dark={true} />
      <RoomAudioRenderer />
    </div>
  );
}

export default function VoiceIntakeScreen({ activeReq, onRequisitionReady, onGoToDonors }) {
  const [language, setLanguage] = useState("English");
  const [lkSession, setLkSession] = useState(null);
  const [error, setError] = useState("");
  const [connecting, setConnecting] = useState(false);
  const [copied, setCopied] = useState(false);
  const [clickStartedAt, setClickStartedAt] = useState(null);
  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState("");
  const [intakeProgress, setIntakeProgress] = useState({});

  useEffect(() => {
    if (activeReq) {
      setEditForm({
        blood_group: activeReq.blood_group,
        component: activeReq.component,
        units_needed: activeReq.units_needed,
        travel_window_minutes: activeReq.travel_window_minutes,
        hospital_location: activeReq.hospital_location,
      });
      setIntakeProgress({
        blood_group: activeReq.blood_group,
        component: formatComponent(activeReq.component),
        units_needed: activeReq.units_needed,
        travel_window_minutes: activeReq.travel_window_minutes,
        hospital_location: activeReq.hospital_location,
      });
    } else {
      setIntakeProgress({});
    }
  }, [activeReq]);

  async function startIntakeCall() {
    setClickStartedAt(performance.now());
    setIntakeProgress({});
    setConnecting(true);
    setError("");
    try {
      const [tok, stream] = await Promise.all([
        api.createLiveKitToken({ mode: "coordinator_intake", language }),
        navigator.mediaDevices.getUserMedia({ audio: true }),
      ]);
      stream.getTracks().forEach((t) => t.stop());
      setLkSession(tok);
    } catch (err) {
      setError(err.message || "Could not start voice intake call.");
    } finally {
      setConnecting(false);
    }
  }

  async function saveReqEdits(e) {
    e.preventDefault();
    if (!activeReq || !editForm) return;
    setSavingEdit(true);
    setEditError("");
    try {
      const res = await api.updateRequisition(activeReq.id, editForm);
      onRequisitionReady(res.requisition);
      setEditing(false);
    } catch (err) {
      setEditError(err.message || "Could not update details.");
    } finally {
      setSavingEdit(false);
    }
  }

  const baseOrigin = import.meta.env.VITE_PUBLIC_BASE_URL || window.location.origin;
  const joinUrl = activeReq ? activeReq.join_url || `${baseOrigin}/?join=${activeReq.id}` : "";
  const waShareUrl = activeReq
    ? `https://wa.me/?text=${encodeURIComponent(
        `Urgent ${activeReq.blood_group} ${formatComponent(activeReq.component)} needed at ${activeReq.hospital_location} within ${activeReq.travel_window_minutes} mins. Tap to complete quick voice pre-screening: ${joinUrl}`
      )}`
    : "";

  return (
    <div className="max-w-3xl mx-auto w-full flex flex-col justify-center min-h-[calc(100vh-180px)]">
      {!activeReq || lkSession ? (
        /* Stage 1: Full-width Voice Intake */
        <section className="bg-sand-50 text-ink-900 rounded-[24px] p-6 sm:p-8 shadow-lg space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-2xl font-semibold text-ink-900">Voice intake</h2>
              <p className="text-sm text-forest-800 mt-1">
                Speak the 5 details naturally. The call ends automatically once ready.
              </p>
            </div>

            <select
              aria-label="Intake language"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              disabled={Boolean(lkSession)}
              className="px-3.5 py-2 border border-sage-100 rounded-xl text-sm bg-white text-ink-900"
            >
              {LANGUAGES.map((l) => (
                <option key={l} value={l}>{l}</option>
              ))}
            </select>
          </div>

          {/* 5-item live checklist */}
          <ul className="grid grid-cols-1 sm:grid-cols-2 gap-3 bg-cream-100 rounded-2xl p-5 border border-sage-100">
            {[
              { key: "blood_group", label: INTAKE_CHECKLIST[0] },
              { key: "component", label: INTAKE_CHECKLIST[1] },
              { key: "units_needed", label: INTAKE_CHECKLIST[2] },
              { key: "travel_window_minutes", label: INTAKE_CHECKLIST[3] },
              { key: "hospital_location", label: INTAKE_CHECKLIST[4] },
            ].map((item, idx) => {
              const val = intakeProgress[item.key];
              const done = Boolean(val);
              const displayVal =
                typeof val === "string" || typeof val === "number"
                  ? item.key === "travel_window_minutes"
                    ? `${val} mins`
                    : String(val)
                  : "";
              return (
                <li
                  key={item.key}
                  className={`flex items-center gap-2.5 text-sm transition-colors ${
                    done ? "text-mint-700 font-medium" : "text-ink-900"
                  }`}
                >
                  <span
                    className={`w-6 h-6 rounded-full text-xs font-semibold flex items-center justify-center shrink-0 transition-colors ${
                      done ? "bg-mint-700 text-white" : "bg-forest-800 text-cream-100"
                    }`}
                  >
                    {done ? <Check className="w-3.5 h-3.5" /> : idx + 1}
                  </span>
                  <span className="truncate">
                    {item.label}
                    {displayVal ? <span className="text-xs font-semibold ml-1.5">· {displayVal}</span> : null}
                  </span>
                </li>
              );
            })}
          </ul>

          {error && (
            <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-500 font-medium">
              {error}
            </div>
          )}

          {!lkSession ? (
            <button
              type="button"
              onClick={startIntakeCall}
              disabled={connecting}
              className="w-full py-4 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-base font-semibold inline-flex items-center justify-center gap-2 shadow-lg shadow-orange-500/25 disabled:opacity-50 transition-colors"
            >
              <PhoneCall className="w-5 h-5" />
              {connecting ? "Connecting..." : "Start voice intake"}
            </button>
          ) : (
            <LiveKitRoom
              token={lkSession.token}
              serverUrl={lkSession.url}
              connect={true}
              audio={true}
              video={false}
              onDisconnected={() => setLkSession(null)}
            >
              <IntakeCallInner
                clickStartedAt={clickStartedAt}
                onProgress={(fields) => setIntakeProgress((prev) => ({ ...prev, ...fields }))}
                onRequisitionReady={(req) => {
                  onRequisitionReady(req);
                  setTimeout(() => setLkSession(null), 4200);
                }}
                onDisconnect={() => setLkSession(null)}
              />
            </LiveKitRoom>
          )}
        </section>
      ) : (
        /* Stage 2: Donor Link Card replaces Voice Intake in place */
        <section className="bg-sand-50 text-ink-900 rounded-[24px] p-6 sm:p-8 shadow-lg space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-mint-700">
              <CheckCircle2 className="w-6 h-6 shrink-0" />
              <span className="text-lg font-semibold">Donor screening link ready</span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setEditing(!editing)}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-cream-100 border border-sage-100 hover:bg-white text-xs font-medium text-ink-900"
              >
                <Edit3 className="w-3.5 h-3.5" /> {editing ? "Cancel" : "Edit"}
              </button>
              <button
                type="button"
                onClick={startIntakeCall}
                disabled={connecting}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-xs font-medium"
              >
                <PhoneCall className="w-3.5 h-3.5" /> New voice intake
              </button>
            </div>
          </div>

          {!editing ? (
            <div className="flex flex-wrap gap-2">
              <span className="px-3.5 py-1.5 rounded-full bg-forest-900 text-cream-100 text-xs font-semibold">
                {activeReq.blood_group}
              </span>
              <span className="px-3.5 py-1.5 rounded-full bg-cream-100 border border-sage-100 text-xs font-medium">
                {formatComponent(activeReq.component)}
              </span>
              <span className="px-3.5 py-1.5 rounded-full bg-cream-100 border border-sage-100 text-xs font-medium">
                {activeReq.units_needed} {activeReq.units_needed === 1 ? "unit" : "units"}
              </span>
              <span className="px-3.5 py-1.5 rounded-full bg-cream-100 border border-sage-100 text-xs font-medium">
                Within {activeReq.travel_window_minutes} mins
              </span>
              <span className="px-3.5 py-1.5 rounded-full bg-cream-100 border border-sage-100 text-xs font-medium">
                {activeReq.hospital_location}
              </span>
            </div>
          ) : (
            <form onSubmit={saveReqEdits} className="space-y-3 bg-white p-4 rounded-2xl border border-sage-100">
              {editError && <div className="text-xs text-red-500 font-medium">{editError}</div>}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                <div>
                  <label className="block text-[11px] font-medium text-forest-800 mb-1">Blood group</label>
                  <select
                    value={editForm.blood_group}
                    onChange={(e) => setEditForm({ ...editForm, blood_group: e.target.value })}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-sage-100 text-xs bg-sand-50"
                  >
                    {BLOOD_GROUPS.map((bg) => (
                      <option key={bg} value={bg}>{bg}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-forest-800 mb-1">Component</label>
                  <select
                    value={editForm.component}
                    onChange={(e) => setEditForm({ ...editForm, component: e.target.value })}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-sage-100 text-xs bg-sand-50"
                  >
                    <option value="WHOLE_BLOOD">Regular blood</option>
                    <option value="PLATELETS">Platelets</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-forest-800 mb-1">Units (1-5)</label>
                  <input
                    type="number"
                    min={1}
                    max={5}
                    value={editForm.units_needed}
                    onChange={(e) => setEditForm({ ...editForm, units_needed: Number(e.target.value) })}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-sage-100 text-xs bg-sand-50"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-forest-800 mb-1">Time window</label>
                  <select
                    value={editForm.travel_window_minutes}
                    onChange={(e) => setEditForm({ ...editForm, travel_window_minutes: Number(e.target.value) })}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-sage-100 text-xs bg-sand-50"
                  >
                    <option value={60}>60 mins</option>
                    <option value={120}>120 mins</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-[11px] font-medium text-forest-800 mb-1">Hospital name, city</label>
                <input
                  type="text"
                  value={editForm.hospital_location}
                  onChange={(e) => setEditForm({ ...editForm, hospital_location: e.target.value })}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-sage-100 text-xs bg-sand-50"
                />
              </div>
              <button
                type="submit"
                disabled={savingEdit}
                className="w-full py-2.5 rounded-full bg-forest-900 text-cream-100 text-xs font-semibold"
              >
                {savingEdit ? "Saving..." : "Save changes"}
              </button>
            </form>
          )}

          {/* QR Code + Link */}
          <div className="bg-cream-100 rounded-2xl p-5 border border-sage-100 flex flex-col sm:flex-row items-center gap-5">
            <div className="p-2.5 bg-white rounded-xl border border-sage-100 shrink-0">
              <QRCodeSVG value={joinUrl} size={112} fgColor="#14281C" bgColor="#FFFFFF" />
            </div>
            <div className="min-w-0 flex-1 space-y-3 text-center sm:text-left">
              <div className="text-xs font-mono text-forest-800 break-all bg-white px-3 py-2 rounded-xl border border-sage-100">
                {joinUrl}
              </div>
              <div className="flex flex-wrap justify-center sm:justify-start gap-2.5">
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(joinUrl);
                    setCopied(true);
                    setTimeout(() => setCopied(false), 2000);
                  }}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full border border-sage-100 bg-white hover:bg-sand-50 text-xs font-medium"
                >
                  {copied ? <Check className="w-3.5 h-3.5 text-mint-700" /> : <Copy className="w-3.5 h-3.5" />}
                  {copied ? "Copied" : "Copy link"}
                </button>
                <a
                  href={waShareUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-mint-700 hover:opacity-90 text-white text-xs font-medium"
                >
                  <Share2 className="w-3.5 h-3.5" /> WhatsApp
                </a>
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={onGoToDonors}
            className="w-full py-3.5 rounded-full bg-forest-900 hover:bg-forest-800 text-cream-100 text-sm font-semibold inline-flex items-center justify-center gap-2 transition-colors"
          >
            Open donor responses <ArrowRight className="w-4 h-4" />
          </button>
        </section>
      )}
    </div>
  );
}

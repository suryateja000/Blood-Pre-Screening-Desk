import React, { useEffect, useState } from "react";
import { useTrackVolume } from "@livekit/components-react";
import { Mic } from "lucide-react";

const STATE_TEXT = {
  disconnected: "Connecting...",
  connecting: "Connecting...",
  initializing: "Connecting...",
  listening: "Listening — speak naturally",
  thinking: "Checking details...",
  speaking: "Assistant speaking",
};

export default function VoiceOrb({ agentState = "connecting", audioTrack, size = "md", dark = false }) {
  const rawVolume = useTrackVolume(audioTrack);
  const [pulsePhase, setPulsePhase] = useState(0);

  useEffect(() => {
    if (agentState !== "thinking") return;
    const id = setInterval(() => setPulsePhase((p) => (p + 1) % 3), 350);
    return () => clearInterval(id);
  }, [agentState]);

  const vol = Math.min(1, Math.max(0, Number.isFinite(rawVolume) ? rawVolume : 0));
  const isSpeaking = agentState === "speaking";
  const isListening = agentState === "listening";
  const isThinking = agentState === "thinking";
  const isConnecting = !isSpeaking && !isListening && !isThinking;

  const scaleOuter = isSpeaking ? 1 + vol * 0.28 : isListening ? 1.06 : 1;
  const scaleMid = isSpeaking ? 1 + vol * 0.18 : isListening ? 1.03 : 1;

  const boxSize = size === "lg" ? "w-44 h-44" : "w-32 h-32";
  const coreSize = size === "lg" ? "w-20 h-20" : "w-16 h-16";

  const ringBase = dark ? "border-mint-400/25" : "border-forest-700/20";
  const ringMid = dark ? "border-mint-400/45" : "border-forest-700/35";
  const coreBg = isSpeaking
    ? "bg-orange-500 text-white shadow-lg shadow-orange-500/30"
    : isListening
    ? "bg-mint-700 text-white shadow-lg shadow-mint-700/25"
    : "bg-forest-800 text-cream-100";

  const labelColor = dark ? "text-cream-100" : "text-ink-900";
  const labelText = STATE_TEXT[agentState] || STATE_TEXT.connecting;

  return (
    <div className="flex flex-col items-center justify-center gap-3 select-none">
      <div className={`relative flex items-center justify-center ${boxSize}`}>
        {/* Outer ring */}
        <div
          style={{ transform: `scale(${scaleOuter})` }}
          className={`absolute inset-0 rounded-full border-2 transition-transform duration-150 motion-reduce:transition-none ${ringBase} ${
            isConnecting ? "animate-pulse motion-reduce:animate-none" : ""
          }`}
        />
        {/* Middle ring */}
        <div
          style={{ transform: `scale(${scaleMid})` }}
          className={`absolute inset-3 rounded-full border-2 transition-transform duration-150 motion-reduce:transition-none ${ringMid} ${
            isListening ? "animate-pulse motion-reduce:animate-none" : ""
          }`}
        />
        {/* Inner core */}
        <div
          className={`relative z-10 ${coreSize} rounded-full flex items-center justify-center transition-colors duration-200 motion-reduce:transition-none ${coreBg}`}
        >
          {isThinking ? (
            <div className="flex items-center gap-1.5" aria-hidden="true">
              {[0, 1, 2].map((i) => (
                <span
                  key={i}
                  className={`w-2 h-2 rounded-full bg-cream-100 transition-opacity duration-200 ${
                    pulsePhase === i ? "opacity-100 scale-110" : "opacity-40"
                  }`}
                />
              ))}
            </div>
          ) : (
            <Mic className="w-7 h-7" aria-hidden="true" />
          )}
        </div>
      </div>

      <div
        aria-live="polite"
        className={`text-sm font-medium tracking-tight text-center ${labelColor}`}
      >
        {labelText}
      </div>
    </div>
  );
}

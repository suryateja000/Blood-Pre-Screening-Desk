import React, { useEffect, useState } from "react";
import { AlertCircle, ArrowRight, Check, CheckCircle2, Copy, Mic, Share2, StopCircle, XCircle } from "lucide-react";
import { api } from "../api";
import { formatComponent, formatDeferralReason, formatStatus } from "../copy";

const STATE_STYLES = {
  PRE_SCREENING: { chip: "bg-orange-500/15 text-orange-600 border-orange-500/30", icon: Mic },
  CONFIRMED: { chip: "bg-mint-400/25 text-mint-700 border-mint-700/30", icon: CheckCircle2 },
  DEFERRED: { chip: "bg-red-500/10 text-red-500 border-red-500/30", icon: XCircle },
  FLAGGED_FOR_HUMAN: { chip: "bg-orange-500/15 text-orange-600 border-orange-500/30", icon: AlertCircle },
  AUTO_STOPPED: { chip: "bg-sage-100 text-forest-800 border-sage-100", icon: StopCircle },
};

export default function WaveBoardScreen({ requisitionId, onGoToReport }) {
  const [data, setData] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!requisitionId) return;
    let active = true;
    async function load() {
      try {
        const res = await api.getRequisition(requisitionId);
        if (active) setData(res);
      } catch {
        // ignore
      }
    }
    load();
    const id = setInterval(load, 1500);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [requisitionId]);

  if (!requisitionId) {
    return (
      <div className="bg-sand-50 text-ink-900 rounded-[20px] p-10 text-center text-sm text-forest-800">
        No active request yet. Start a voice intake call first to generate a donor link.
      </div>
    );
  }

  if (!data) {
    return (
      <div className="bg-sand-50 text-ink-900 rounded-[20px] p-10 text-center text-sm text-forest-800">
        Loading donor responses...
      </div>
    );
  }

  const { requisition, waves, calls, summary } = data;
  const target = requisition.units_needed + 1;
  const latestAutoStopped = waves.find((w) => w.stopped_at);
  const inCallCount = calls.filter((c) => c.state === "PRE_SCREENING").length;
  const baseOrigin = import.meta.env.VITE_PUBLIC_BASE_URL || window.location.origin;
  const joinUrl = requisition.join_url || `${baseOrigin}/?join=${requisition.id}`;
  const waShareUrl = `https://wa.me/?text=${encodeURIComponent(
    `Urgent ${requisition.blood_group} ${formatComponent(requisition.component)} needed at ${requisition.hospital_location} within ${requisition.travel_window_minutes} mins. Tap to complete quick voice pre-screening: ${joinUrl}`
  )}`;

  return (
    <div className="space-y-6">
      {/* 4 Stat Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-sand-50 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Confirmed (pre-screened)</div>
          <div className="font-numeral text-4xl text-mint-700 mt-1">
            {summary.confirmed} <span className="text-xl text-forest-800/70">/ {target}</span>
          </div>
        </div>
        <div className="bg-cream-100 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">In call now</div>
          <div className="font-numeral text-4xl text-ink-900 mt-1">{inCallCount}</div>
        </div>
        <div className="bg-cream-100 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Deferred</div>
          <div className="font-numeral text-4xl text-red-500 mt-1">{summary.deferred}</div>
        </div>
        <div className="bg-cream-100 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Needs callback</div>
          <div className="font-numeral text-4xl text-orange-600 mt-1">{summary.flagged_for_human}</div>
        </div>
      </div>

      {/* Requirement Summary + Actions */}
      <div className="bg-sand-50 text-ink-900 rounded-[20px] p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-forest-700">
            Live donor responses · {requisition.requisition_number}
          </div>
          <h2 className="text-lg font-semibold text-ink-900 mt-0.5">
            {requisition.units_needed} {requisition.units_needed === 1 ? "unit" : "units"} {requisition.blood_group}{" "}
            {formatComponent(requisition.component)} · {requisition.hospital_location}
          </h2>
          <p className="text-xs text-forest-800 mt-0.5">
            Reach within {requisition.travel_window_minutes} mins · Joined via link: {summary.calls_placed}
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              navigator.clipboard?.writeText(joinUrl);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full border border-sage-100 bg-white hover:bg-cream-100 text-xs font-medium text-ink-900"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-mint-700" /> : <Copy className="w-3.5 h-3.5" />}
            {copied ? "Copied" : "Copy link"}
          </button>
          <a
            href={waShareUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-mint-700 hover:opacity-90 text-white text-xs font-medium"
          >
            <Share2 className="w-3.5 h-3.5" /> WhatsApp
          </a>
          <button
            type="button"
            onClick={onGoToReport}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold"
          >
            Readiness report <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {latestAutoStopped && (
        <div className="p-4 rounded-2xl bg-mint-400/20 border border-mint-400/40 text-cream-100 text-xs font-medium flex items-center gap-2">
          <StopCircle className="w-4 h-4 text-mint-400 shrink-0" />
          <span>Requirement filled — {latestAutoStopped.stop_reason} (Stopped at {latestAutoStopped.stopped_at})</span>
        </div>
      )}

      {calls.length === 0 ? (
        <div className="bg-cream-100 text-ink-900 rounded-[20px] p-8 text-center space-y-2">
          <div className="text-sm font-semibold">Waiting for donors to open the screening link</div>
          <div className="text-xs font-mono text-forest-800 break-all">{joinUrl}</div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {calls.map((c) => {
            const st = STATE_STYLES[c.state] || STATE_STYLES.PRE_SCREENING;
            const Icon = st.icon;
            const stepIdx = c.step_index || 1;
            const stepTot = c.step_total || 11;
            const pct = Math.round((stepIdx / stepTot) * 100);
            return (
              <div key={c.id} className="bg-sand-50 text-ink-900 rounded-[20px] p-5 shadow-sm space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-[11px] font-semibold ${st.chip}`}>
                    <Icon className="w-3.5 h-3.5" />
                    {formatStatus(c.state)}
                  </span>
                  <span className="text-xs text-forest-800">{c.language}</span>
                </div>

                <div>
                  <div className="text-base font-semibold text-ink-900">{c.donor_name}</div>
                  <div className="text-xs font-mono text-forest-800 mt-0.5">{c.phone_masked}</div>
                </div>

                {c.state === "PRE_SCREENING" && (
                  <div className="space-y-1">
                    <div className="flex justify-between text-[11px] text-forest-800">
                      <span>Screening progress</span>
                      <span>
                        {stepIdx} / {stepTot}
                      </span>
                    </div>
                    <div className="h-1.5 w-full rounded-full bg-sage-100 overflow-hidden">
                      <div className="h-full bg-forest-800 rounded-full transition-all" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                )}

                {c.eta_minutes != null && (
                  <div className="text-xs font-medium text-mint-700">ETA: {c.eta_minutes} mins</div>
                )}
                {c.reason && c.state !== "CONFIRMED" && (
                  <div className="text-xs text-ink-900/80 bg-cream-100 rounded-xl p-2.5 border border-sage-100">
                    {formatDeferralReason(c.reason)}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

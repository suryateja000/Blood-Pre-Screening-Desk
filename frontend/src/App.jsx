import React, { useEffect, useState } from "react";
import { api, getSessionToken, setSessionToken } from "./api";
import AboutPanel from "./components/AboutPanel";
import DonorJoinPage from "./components/DonorJoinPage";
import ReadinessReportScreen from "./components/ReadinessReportScreen";
import Shell from "./components/Shell";
import VoiceIntakeScreen from "./components/VoiceIntakeScreen";
import WaveBoardScreen from "./components/WaveBoardScreen";

export default function App() {
  const joinReqId = new URLSearchParams(window.location.search).get("join");
  if (joinReqId) {
    return <DonorJoinPage reqId={joinReqId} />;
  }

  const [ready, setReady] = useState(() => Boolean(getSessionToken()));
  const [screen, setScreen] = useState(() => {
    const s = sessionStorage.getItem("bp_screen") || "intake";
    return s === "waves" ? "responses" : s;
  });
  const [activeReq, setActiveReq] = useState(() => {
    try {
      const saved = sessionStorage.getItem("bp_active_req");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });

  useEffect(() => {
    let active = true;
    async function ensureSession() {
      if (getSessionToken()) {
        if (active) setReady(true);
        return;
      }
      try {
        const res = await api.login("APOLLO-VSKP-001", "DEMO-2026");
        setSessionToken(res.session_token);
      } catch {
        // ignore and allow UI render
      } finally {
        if (active) setReady(true);
      }
    }
    ensureSession();

    const onExpired = () => {
      setSessionToken("");
      ensureSession();
    };
    window.addEventListener("bp:session-expired", onExpired);
    return () => {
      active = false;
      window.removeEventListener("bp:session-expired", onExpired);
    };
  }, []);

  useEffect(() => {
    sessionStorage.setItem("bp_screen", screen);
  }, [screen]);

  useEffect(() => {
    if (activeReq) {
      sessionStorage.setItem("bp_active_req", JSON.stringify(activeReq));
    } else {
      sessionStorage.removeItem("bp_active_req");
    }
  }, [activeReq]);

  async function handleReset() {
    try {
      await api.resetDemo();
    } catch {
      // ignore
    }
    setActiveReq(null);
    setScreen("intake");
  }

  if (!ready) {
    return (
      <div className="min-h-screen bg-forest-950 flex items-center justify-center text-cream-100 text-sm">
        Loading Blood Pre-Screening Desk...
      </div>
    );
  }

  return (
    <Shell
      activeTab={screen}
      onSelectTab={setScreen}
      activeReq={activeReq}
      onReset={handleReset}
    >
      {/* Keep tabs mounted (hidden via CSS) so switching tabs never loses or reloads state */}
      <div className={screen === "intake" ? "block" : "hidden"}>
        <VoiceIntakeScreen
          activeReq={activeReq}
          onRequisitionReady={setActiveReq}
          onGoToDonors={() => setScreen("responses")}
        />
      </div>
      <div className={screen === "responses" ? "block" : "hidden"}>
        <WaveBoardScreen
          requisitionId={activeReq?.id}
          onGoToReport={() => setScreen("report")}
        />
      </div>
      <div className={screen === "report" ? "block" : "hidden"}>
        <ReadinessReportScreen requisitionId={activeReq?.id} />
      </div>
      <div className={screen === "about" ? "block" : "hidden"}>
        <AboutPanel />
      </div>
    </Shell>
  );
}

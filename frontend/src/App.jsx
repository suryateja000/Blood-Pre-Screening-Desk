import React, { useEffect, useState } from "react";
import { api } from "./api";
import AboutPanel from "./components/AboutPanel";
import DonorJoinPage from "./components/DonorJoinPage";
import LoginScreen from "./components/LoginScreen";
import ReadinessReportScreen from "./components/ReadinessReportScreen";
import Shell from "./components/Shell";
import VoiceIntakeScreen from "./components/VoiceIntakeScreen";
import WaveBoardScreen from "./components/WaveBoardScreen";

export default function App() {
  const joinReqId = new URLSearchParams(window.location.search).get("join");
  if (joinReqId) {
    return <DonorJoinPage reqId={joinReqId} />;
  }

  const [authData, setAuthData] = useState(() => {
    try {
      const saved = sessionStorage.getItem("bp_auth_data");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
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
    const onExpired = () => {
      setAuthData(null);
      setActiveReq(null);
    };
    window.addEventListener("bp:session-expired", onExpired);
    return () => window.removeEventListener("bp:session-expired", onExpired);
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

  function handleLoggedIn(res) {
    setAuthData(res);
    sessionStorage.setItem("bp_auth_data", JSON.stringify(res));
  }

  async function handleReset() {
    try {
      await api.resetDemo();
    } catch {
      // ignore
    }
    setActiveReq(null);
    setScreen("intake");
  }

  if (!authData) {
    return <LoginScreen onLoggedIn={handleLoggedIn} />;
  }

  return (
    <Shell
      activeTab={screen}
      onSelectTab={setScreen}
      hospitalName={authData.hospital?.name}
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

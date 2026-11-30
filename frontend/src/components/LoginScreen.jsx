import React, { useState } from "react";
import { Lock } from "lucide-react";
import { api, setSessionToken } from "../api";
import { signInCoordinatorWithToken } from "../firebase";

export default function LoginScreen({ onLoggedIn }) {
  const [hospitalId, setHospitalId] = useState("APOLLO-VSKP-001");
  const [coordinatorCode, setCoordinatorCode] = useState("DEMO-2026");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await api.login(hospitalId, coordinatorCode);
      setSessionToken(res.session_token);
      await signInCoordinatorWithToken(res.firebase_custom_token);
      onLoggedIn(res);
    } catch (err) {
      setError(err.message || "Verification failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-forest-950 flex flex-col justify-center items-center px-4 py-8">
      <div className="max-w-md w-full bg-sand-50 text-ink-900 rounded-[24px] shadow-2xl p-6 space-y-5">
        <div className="flex items-center justify-between">
          <span className="px-2.5 py-1 rounded-full text-xs font-medium bg-sage-100 text-forest-900">
            Blood Bank Desk
          </span>
          <Lock className="w-5 h-5 text-forest-800" />
        </div>

        <div>
          <h1 className="text-xl font-semibold text-ink-900">Coordinator verification</h1>
          <p className="text-xs text-forest-800 mt-1">
            Sign in with your hospital blood bank credentials to open the pre-screening desk.
          </p>
        </div>

        <div className="p-3.5 rounded-2xl bg-cream-100 border border-sage-100 text-xs text-ink-900 space-y-1">
          <div className="font-semibold">Demo credentials</div>
          <div>Hospital ID: <code className="font-mono font-bold">APOLLO-VSKP-001</code></div>
          <div>Coordinator Code: <code className="font-mono font-bold">DEMO-2026</code></div>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-500 font-medium">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-forest-800 mb-1">Hospital ID</label>
            <input
              type="text"
              value={hospitalId}
              onChange={(e) => setHospitalId(e.target.value)}
              className="w-full px-3.5 py-2.5 border border-sage-100 rounded-xl text-sm bg-white"
              required
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-forest-800 mb-1">Coordinator code</label>
            <input
              type="password"
              value={coordinatorCode}
              onChange={(e) => setCoordinatorCode(e.target.value)}
              className="w-full px-3.5 py-2.5 border border-sage-100 rounded-xl text-sm bg-white"
              required
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-sm font-semibold disabled:opacity-50 shadow-lg shadow-orange-500/25 transition-colors"
          >
            {loading ? "Verifying..." : "Enter pre-screening desk"}
          </button>
        </form>
      </div>
    </div>
  );
}

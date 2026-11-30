import React from "react";
import { CheckCircle2, ShieldCheck } from "lucide-react";

export default function AboutPanel() {
  return (
    <div className="max-w-5xl mx-auto w-full flex flex-col justify-center min-h-[calc(100vh-180px)]">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <section className="bg-sand-50 text-ink-900 rounded-[24px] p-6 sm:p-8 shadow-lg space-y-4">
          <div className="w-10 h-10 rounded-full bg-forest-900 text-cream-100 flex items-center justify-center">
            <CheckCircle2 className="w-5 h-5" />
          </div>
          <h2 className="text-xl font-semibold text-ink-900">About Blood Pre-Screening Desk</h2>
          <p className="text-sm text-forest-800 leading-relaxed">
            Blood Pre-Screening Desk helps hospital blood banks capture urgent blood and platelet requirements by
            voice, share a single screening link with volunteer donors, and organize confirmed pre-screened donors by
            estimated arrival time.
          </p>
          <ul className="space-y-2 text-sm text-forest-800 list-disc list-inside pt-2">
            <li>Voice-first intake in 6 Indian languages.</li>
            <li>One shareable link and QR code per request.</li>
            <li>Live donor response tracking and readiness export (CSV &amp; PDF).</li>
          </ul>
        </section>

        <section className="bg-cream-100 text-ink-900 rounded-[24px] p-6 sm:p-8 shadow-lg space-y-4">
          <div className="w-10 h-10 rounded-full bg-mint-700 text-white flex items-center justify-center">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <h3 className="text-xl font-semibold text-ink-900">Clinical and privacy safeguards</h3>
          <ul className="space-y-2.5 text-sm text-forest-800 list-disc list-inside">
            <li>All eligibility checks are evaluated deterministically on the server; the voice assistant never decides eligibility.</li>
            <li>Cleared respondents are labeled &quot;Confirmed (pre-screened)&quot; only.</li>
            <li>Donor phone numbers remain masked until an audit-logged unmask is requested by a verified coordinator.</li>
            <li>Blood donation is strictly voluntary with no payment or reward features.</li>
          </ul>
        </section>
      </div>
    </div>
  );
}

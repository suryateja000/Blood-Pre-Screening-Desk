import React, { useEffect, useState } from "react";
import { ChevronDown, Download, Eye, FileText, RefreshCw } from "lucide-react";
import jsPDF from "jspdf";
import autoTable from "jspdf-autotable";
import { api } from "../api";
import { formatComponent, formatDeferralReason, formatStatus } from "../copy";

export default function ReadinessReportScreen({ requisitionId }) {
  const [data, setData] = useState(null);
  const [unmaskedMap, setUnmaskedMap] = useState({});
  const [error, setError] = useState("");

  async function load() {
    if (!requisitionId) return;
    try {
      const res = await api.getRequisition(requisitionId);
      setData(res);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    load();
    const id = setInterval(load, 2500);
    return () => clearInterval(id);
  }, [requisitionId]);

  async function handleUnmask(donorId) {
    setError("");
    try {
      const res = await api.unmaskDonor(donorId, requisitionId);
      setUnmaskedMap((prev) => ({ ...prev, [donorId]: `${res.phone_full} (${res.audit_id})` }));
    } catch (err) {
      setError(err.message);
    }
  }

  function handleDownloadPdf() {
    if (!data) return;
    const { requisition, confirmed, deferred, summary, banner, not_assessed } = data;
    const doc = new jsPDF();
    doc.setFontSize(14);
    doc.text(`Readiness Report: ${requisition.requisition_number}`, 14, 16);
    doc.setFontSize(9);
    doc.text(
      `Component: ${formatComponent(requisition.component)} | Blood Group: ${requisition.blood_group} | Units: ${requisition.units_needed}`,
      14,
      23
    );
    doc.text(banner, 14, 29);

    autoTable(doc, {
      startY: 35,
      head: [["Confirmed Donor", "Masked Phone", "Language", "ETA", "Status"]],
      body: confirmed.map((c) => [
        c.donor_name,
        c.phone_masked,
        c.language,
        c.eta_minutes != null ? `${c.eta_minutes} min` : "—",
        "Confirmed (pre-screened)",
      ]),
    });

    const yAfterConfirmed = doc.lastAutoTable.finalY + 8;
    autoTable(doc, {
      startY: yAfterConfirmed,
      head: [["Other Donor", "Status", "Reason", "Next Eligible Date"]],
      body: deferred.map((c) => [
        c.donor_name,
        formatStatus(c.state),
        formatDeferralReason(c.reason || ""),
        c.next_eligible_date || "—",
      ]),
    });

    const yFoot = doc.lastAutoTable.finalY + 8;
    doc.setFontSize(8);
    doc.text(`Not assessed, left to the Medical Officer: ${not_assessed.join(", ")}`, 14, yFoot, { maxWidth: 180 });
    doc.text(
      `Summary: Joined=${summary.calls_placed}, Confirmed=${summary.confirmed}, Deferred=${summary.deferred}, Auto-Stopped=${summary.auto_stopped} | Prototype demo`,
      14,
      yFoot + 12
    );

    doc.save(`${requisition.requisition_number}_readiness.pdf`);
  }

  if (!requisitionId) {
    return (
      <div className="bg-sand-50 text-ink-900 rounded-[20px] p-10 text-center text-sm text-forest-800">
        No requisition selected yet. Start a voice intake call first.
      </div>
    );
  }

  if (!data) {
    return (
      <div className="bg-sand-50 text-ink-900 rounded-[20px] p-10 text-center text-sm text-forest-800">
        Loading readiness report...
      </div>
    );
  }

  const { requisition, confirmed, deferred, summary, not_assessed } = data;

  return (
    <div className="space-y-6 print-sheet">
      {error && (
        <div className="p-3.5 rounded-2xl bg-red-500/15 border border-red-500/30 text-xs text-cream-100">
          {error}
        </div>
      )}

      {/* Big Numeral KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="bg-sand-50 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Joined via link</div>
          <div className="font-numeral text-4xl text-ink-900 mt-1">{summary.calls_placed}</div>
        </div>
        <div className="bg-sand-50 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Confirmed (pre-screened)</div>
          <div className="font-numeral text-4xl text-mint-700 mt-1">{summary.confirmed}</div>
        </div>
        <div className="bg-cream-100 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Deferred</div>
          <div className="font-numeral text-4xl text-red-500 mt-1">{summary.deferred}</div>
        </div>
        <div className="bg-cream-100 text-ink-900 rounded-[20px] p-5 shadow-sm">
          <div className="text-xs font-medium text-forest-800">Completion rate</div>
          <div className="font-numeral text-4xl text-forest-800 mt-1">{summary.screening_completion_rate}%</div>
        </div>
      </div>

      {/* Export Controls */}
      <div className="no-print flex flex-wrap items-center justify-between gap-3 bg-forest-800/80 border border-forest-700 rounded-2xl px-5 py-3 text-xs text-cream-100">
        <div>
          Auto-stop time: <span className="font-mono text-mint-400">{summary.auto_stop_timestamp || "Not triggered yet"}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={load}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full border border-forest-700 bg-forest-900 hover:bg-forest-950 text-xs font-medium text-cream-100"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
          <button
            type="button"
            onClick={() => api.downloadCsv(requisition.id, requisition.requisition_number)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-cream-100 hover:bg-white text-ink-900 text-xs font-semibold"
          >
            <Download className="w-3.5 h-3.5" /> Export CSV
          </button>
          <button
            type="button"
            onClick={handleDownloadPdf}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold"
          >
            <FileText className="w-3.5 h-3.5" /> Download PDF
          </button>
        </div>
      </div>

      {/* Confirmed (pre-screened) ETA-Ranked Table */}
      <section className="bg-sand-50 text-ink-900 rounded-[20px] p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-ink-900">Confirmed (pre-screened) donors — ranked by ETA</h2>
          <span className="text-xs text-forest-800">
            {requisition.blood_group} · {formatComponent(requisition.component)}
          </span>
        </div>

        {confirmed.length === 0 ? (
          <p className="text-sm text-forest-800 py-4">No confirmed donors yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-sage-100 text-xs text-forest-800">
                  <th className="py-2.5 pr-4 font-semibold">Donor</th>
                  <th className="py-2.5 pr-4 font-semibold">Phone (masked)</th>
                  <th className="py-2.5 pr-4 font-semibold">Language</th>
                  <th className="py-2.5 pr-4 font-semibold">ETA</th>
                  <th className="py-2.5 pr-4 font-semibold">Status</th>
                  <th className="no-print py-2.5 font-semibold text-right">Contact</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-sage-100">
                {confirmed.map((c) => (
                  <tr key={c.id}>
                    <td className="py-3 pr-4 font-medium">{c.donor_name}</td>
                    <td className="py-3 pr-4 font-mono text-xs">
                      {unmaskedMap[c.donor_id] || c.phone_masked}
                    </td>
                    <td className="py-3 pr-4 text-xs text-forest-800">{c.language}</td>
                    <td className="py-3 pr-4 font-medium">
                      {c.eta_minutes != null ? `${c.eta_minutes} mins` : "—"}
                    </td>
                    <td className="py-3 pr-4">
                      <span className="px-2.5 py-0.5 rounded-full bg-mint-400/25 text-mint-700 text-xs font-semibold">
                        Confirmed (pre-screened)
                      </span>
                    </td>
                    <td className="no-print py-3 text-right">
                      {!unmaskedMap[c.donor_id] && (
                        <button
                          type="button"
                          onClick={() => handleUnmask(c.donor_id)}
                          className="inline-flex items-center gap-1 px-3 py-1 rounded-full bg-forest-900 hover:bg-forest-800 text-cream-100 text-xs font-medium"
                        >
                          <Eye className="w-3 h-3" /> Unmask
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Deferred / Other Donors */}
      {deferred.length > 0 && (
        <section className="bg-cream-100 text-ink-900 rounded-[20px] p-6 shadow-sm space-y-3">
          <h3 className="text-base font-semibold text-ink-900">Deferred and other calls</h3>
          <div className="divide-y divide-sage-100">
            {deferred.map((c) => (
              <div key={c.id} className="py-3 flex flex-wrap items-center justify-between gap-2 text-sm">
                <div>
                  <span className="font-medium">{c.donor_name}</span>{" "}
                  <span className="font-mono text-xs text-forest-800">({c.phone_masked})</span>
                  <div className="text-xs text-forest-800 mt-0.5">{formatDeferralReason(c.reason)}</div>
                </div>
                <div className="text-right">
                  <span className="px-2.5 py-0.5 rounded-full bg-white border border-sage-100 text-xs font-medium">
                    {formatStatus(c.state)}
                  </span>
                  {c.next_eligible_date && (
                    <div className="text-[11px] text-forest-800 mt-1">Next eligible: {c.next_eligible_date}</div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Collapsed "Not assessed" Card */}
      <details className="bg-cream-100 text-ink-900 rounded-[20px] p-5 shadow-sm group">
        <summary className="flex items-center justify-between cursor-pointer list-none text-sm font-semibold text-ink-900">
          <span>Not assessed, left to the Medical Officer ({not_assessed.length} checks)</span>
          <ChevronDown className="w-4 h-4 text-forest-800 transition-transform group-open:rotate-180" />
        </summary>
        <ul className="mt-3 pt-3 border-t border-sage-100 grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs text-forest-800">
          {not_assessed.map((item) => (
            <li key={item} className="flex items-center gap-2">
              <span className="w-1.5 h-1.5 rounded-full bg-forest-700" />
              <span className="capitalize">{item}</span>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

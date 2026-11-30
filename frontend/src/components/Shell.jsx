import React from "react";
import { ClipboardCheck, Info, PhoneCall, RefreshCw, Users } from "lucide-react";

const NAV_ITEMS = [
  { id: "intake", label: "Intake", icon: PhoneCall },
  { id: "responses", label: "Donors", icon: Users },
  { id: "report", label: "Report", icon: ClipboardCheck },
  { id: "about", label: "About", icon: Info },
];

export default function Shell({
  activeTab,
  onSelectTab,
  hospitalName,
  activeReq,
  onReset,
  children,
}) {
  return (
    <div className="min-h-screen bg-forest-950 text-cream-100 flex flex-col md:flex-row">
      {/* Desktop Left Icon Rail (72px) */}
      <aside
        aria-label="Primary navigation"
        className="no-print hidden md:flex md:flex-col md:items-center md:justify-between md:w-[72px] shrink-0 py-6 bg-forest-950 border-r border-forest-800/60"
      >
        <div className="flex flex-col items-center gap-6">
          <div
            className="w-10 h-10 rounded-xl bg-forest-800 border border-forest-700 flex items-center justify-center text-cream-100 font-numeral text-lg tracking-wide"
            title="Blood Pre-Screening Desk"
          >
            BP
          </div>

          <nav className="flex flex-col items-center gap-3 mt-2">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectTab(item.id)}
                  title={item.label}
                  aria-label={item.label}
                  aria-current={isActive ? "page" : undefined}
                  className={`w-11 h-11 rounded-full flex items-center justify-center transition-colors ${
                    isActive
                      ? "bg-orange-500 text-white shadow-md shadow-orange-500/30"
                      : "bg-forest-900/70 text-cream-100/75 hover:bg-forest-800 hover:text-cream-100"
                  }`}
                >
                  <Icon className="w-5 h-5" />
                </button>
              );
            })}
          </nav>
        </div>

        <div className="w-9 h-9 rounded-full bg-forest-800 border border-forest-700 flex items-center justify-center text-xs font-semibold text-mint-400">
          CO
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 pb-20 md:pb-6 md:p-4">
        <div className="flex-1 bg-forest-900 md:rounded-[28px] border border-forest-800/80 p-4 sm:p-6 lg:p-8 flex flex-col gap-6 shadow-2xl">
          {/* Top Header */}
          <header className="no-print flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-cream-100/90 tracking-tight">
                Blood Pre-Screening Desk
              </span>
              {activeReq && (
                <span className="px-3 py-1 rounded-full bg-forest-950/60 border border-forest-700 text-xs font-mono text-mint-400">
                  {activeReq.requisition_number}
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={onReset}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full border border-forest-700 bg-forest-800/60 hover:bg-forest-800 text-xs font-medium text-cream-100 transition-colors"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              New request
            </button>
          </header>

          {/* Screen Body */}
          <main className="flex-1 min-w-0">{children}</main>
        </div>
      </div>

      {/* Mobile Bottom Nav (< 768px) */}
      <nav
        aria-label="Mobile navigation"
        className="no-print md:hidden fixed bottom-0 inset-x-0 z-40 bg-forest-950 border-t border-forest-800 px-3 py-2 flex items-center justify-around"
      >
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectTab(item.id)}
              aria-current={isActive ? "page" : undefined}
              className={`flex flex-col items-center gap-1 px-3 py-1 rounded-xl text-[11px] font-medium transition-colors ${
                isActive ? "text-orange-500" : "text-cream-100/70"
              }`}
            >
              <span
                className={`w-8 h-8 rounded-full flex items-center justify-center ${
                  isActive ? "bg-orange-500 text-white" : ""
                }`}
              >
                <Icon className="w-4 h-4" />
              </span>
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}

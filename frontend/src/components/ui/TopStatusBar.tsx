"use client";

import { CalendarCheck, Menu, Sparkles } from "lucide-react";

interface TopStatusBarProps {
  onToggleMobileSidebar: () => void;
  onTogglePlanner: () => void;
}

export function TopStatusBar({
  onToggleMobileSidebar,
  onTogglePlanner,
}: TopStatusBarProps) {
  return (
    <header className="relative z-30 flex h-14 shrink-0 items-center justify-between border-b border-white/10 bg-[#09090B]/85 px-4 backdrop-blur-xl lg:px-5">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onToggleMobileSidebar}
          aria-label="Menüyü aç"
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 bg-white/[0.03] text-zinc-400 transition-colors hover:border-white/20 hover:text-zinc-100 lg:hidden"
        >
          <Menu className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg border border-white/15 bg-gradient-to-b from-white/[0.12] to-white/[0.02] shadow-inner shadow-white/10">
            <Sparkles className="h-4 w-4 text-zinc-100" />
          </div>
          <span className="text-sm font-semibold tracking-tight text-zinc-100">
            Kişisel Asistan
          </span>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onTogglePlanner}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 text-xs font-medium text-zinc-300 transition-colors hover:border-white/20 hover:text-white xl:hidden"
        >
          <CalendarCheck className="h-3.5 w-3.5" />
          Planım
        </button>
      </div>
    </header>
  );
}

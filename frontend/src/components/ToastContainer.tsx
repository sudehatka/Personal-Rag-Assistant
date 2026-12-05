"use client";

import { AnimatePresence, motion } from "framer-motion";
import { AlertCircle, CheckCircle2, CopyCheck, Info, X } from "lucide-react";
import type { ToastItem } from "@/lib/types";

interface ToastContainerProps {
  toasts: ToastItem[];
  onDismiss: (id: string) => void;
}

const VARIANT_STYLES: Record<
  ToastItem["variant"],
  { border: string; iconColor: string; icon: typeof CheckCircle2 }
> = {
  success: {
    border: "border-emerald-500/25",
    iconColor: "text-emerald-400",
    icon: CheckCircle2,
  },
  warning: {
    border: "border-amber-500/25",
    iconColor: "text-amber-400",
    icon: CopyCheck,
  },
  error: {
    border: "border-rose-500/25",
    iconColor: "text-rose-400",
    icon: AlertCircle,
  },
  info: {
    border: "border-white/15",
    iconColor: "text-zinc-300",
    icon: Info,
  },
};

export function ToastContainer({ toasts, onDismiss }: ToastContainerProps) {
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-full max-w-sm flex-col gap-2.5 px-4 sm:px-0"
    >
      <AnimatePresence mode="popLayout">
        {toasts.map((toast) => {
          const style = VARIANT_STYLES[toast.variant];
          const Icon = style.icon;
          return (
            <motion.div
              key={toast.id}
              layout
              initial={{ opacity: 0, y: 16, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 8, scale: 0.96 }}
              transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
              className={`pointer-events-auto flex items-start gap-3 rounded-xl border ${style.border} bg-zinc-950/90 px-4 py-3 shadow-2xl shadow-black/60 backdrop-blur-xl`}
            >
              <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${style.iconColor}`} />
              <div className="min-w-0 flex-1">
                <p className="text-[13px] font-medium text-zinc-100">
                  {toast.title}
                </p>
                {toast.description && (
                  <p className="mt-0.5 text-xs leading-relaxed text-zinc-400">
                    {toast.description}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => onDismiss(toast.id)}
                aria-label="Bildirimi kapat"
                className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}

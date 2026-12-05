"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Briefcase,
  FileArchive,
  FileUp,
  Info,
  Loader2,
  ShieldCheck,
  X,
} from "lucide-react";
import { DEFAULT_CATEGORIES, LINKEDIN_ALLOWED_EXTENSIONS } from "@/lib/types";

interface LinkedInImportModalProps {
  open: boolean;
  isUploading: boolean;
  uploadingFilename: string | null;
  onClose: () => void;
  onUploadFiles: (files: File[], category: string) => Promise<boolean>;
}

const SUPPORTED_TABLES = [
  "Profile",
  "Positions",
  "Education",
  "Skills",
  "Connections",
  "Messages",
  "Shares",
  "Recommendations",
  "Invitations",
];

const CATEGORY_LABELS: Record<string, string> = {
  genel: "Genel",
  okul: "Okul",
  iş: "İş",
  kişisel: "Kişisel",
};

export function LinkedInImportModal({
  open,
  isUploading,
  uploadingFilename,
  onClose,
  onUploadFiles,
}: LinkedInImportModalProps) {
  const [selectedCategory, setSelectedCategory] = useState<string>("iş");
  const [isDragging, setIsDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !isUploading) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, isUploading, onClose]);

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || isUploading) return;
    const files = Array.from(fileList);
    const shouldClose = await onUploadFiles(files, selectedCategory);
    if (inputRef.current) {
      inputRef.current.value = "";
    }
    if (shouldClose) {
      onClose();
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="linkedin-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          {/* Arka Plan Karartma */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => !isUploading && onClose()}
            className="fixed inset-0 bg-black/75 backdrop-blur-md"
          />

          {/* Modal Kartı */}
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.96 }}
            transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
            className="relative z-10 w-full max-w-lg overflow-hidden rounded-2xl border border-white/10 bg-[#0C0C0F]/95 shadow-2xl shadow-black/80 backdrop-blur-2xl"
          >
            {/* Üst Başlık */}
            <div className="flex items-start justify-between gap-4 border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-sky-400/25 bg-sky-500/10 text-sky-400">
                  <Briefcase className="h-5 w-5" />
                </div>
                <div>
                  <h2
                    id="linkedin-modal-title"
                    className="text-sm font-semibold tracking-tight text-zinc-100"
                  >
                    LinkedIn Veri Arşivini İçe Aktar
                  </h2>
                  <p className="mt-0.5 text-xs text-zinc-400">
                    &ldquo;Verilerimi İndir&rdquo; çıktısındaki{" "}
                    <span className="font-mono text-zinc-300">.zip</span> veya
                    tekil <span className="font-mono text-zinc-300">.csv</span>{" "}
                    dosyalarını indeksleyin.
                  </p>
                </div>
              </div>

              <button
                type="button"
                disabled={isUploading}
                onClick={onClose}
                aria-label="Modalı kapat"
                className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200 disabled:opacity-40"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* İçerik */}
            <div className="space-y-4 px-5 py-5">
              {/* Desteklenen LinkedIn Tabloları */}
              <div className="space-y-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  Otomatik Ayrıştırılan LinkedIn Verileri
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {SUPPORTED_TABLES.map((name) => (
                    <span
                      key={name}
                      className="rounded-md border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] text-zinc-400"
                    >
                      {name}.csv
                    </span>
                  ))}
                </div>
              </div>

              {/* Kategori Seçici */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                    Kategori Etiketi
                  </p>
                  <span className="font-mono text-[10px] text-zinc-500">
                    source_type: linkedin
                  </span>
                </div>
                <div className="grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
                  {DEFAULT_CATEGORIES.map((category) => {
                    const active = selectedCategory === category;
                    return (
                      <button
                        key={category}
                        type="button"
                        disabled={isUploading}
                        onClick={() => setSelectedCategory(category)}
                        className={`relative rounded-lg px-2 py-1.5 text-xs font-medium transition-colors ${
                          active
                            ? "text-zinc-950"
                            : "text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {active && (
                          <motion.span
                            layoutId="linkedin-modal-category-pill"
                            transition={{
                              type: "spring",
                              stiffness: 420,
                              damping: 32,
                            }}
                            className="absolute inset-0 rounded-lg bg-zinc-100 shadow-sm"
                          />
                        )}
                        <span className="relative z-10">
                          {CATEGORY_LABELS[category] ?? category}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Sürükle-Bırak Alanı */}
              <motion.div
                whileHover={{ scale: isUploading ? 1 : 1.005 }}
                whileTap={{ scale: isUploading ? 1 : 0.995 }}
                onDragEnter={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  if (!isUploading) setIsDragging(true);
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  if (!isUploading) setIsDragging(true);
                }}
                onDragLeave={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsDragging(false);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsDragging(false);
                  void handleFiles(e.dataTransfer.files);
                }}
                onClick={() => !isUploading && inputRef.current?.click()}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if ((e.key === "Enter" || e.key === " ") && !isUploading) {
                    e.preventDefault();
                    inputRef.current?.click();
                  }
                }}
                className={`group cursor-pointer rounded-2xl border border-dashed px-6 py-8 text-center transition-all ${
                  isDragging
                    ? "border-sky-400/60 bg-sky-500/[0.08]"
                    : "border-white/15 bg-white/[0.02] hover:border-white/30 hover:bg-white/[0.04]"
                } ${isUploading ? "pointer-events-none opacity-80" : ""}`}
              >
                <input
                  ref={inputRef}
                  type="file"
                  multiple
                  accept={LINKEDIN_ALLOWED_EXTENSIONS.join(",")}
                  className="hidden"
                  onChange={(e) => void handleFiles(e.target.files)}
                />

                <div className="flex flex-col items-center gap-2.5">
                  <div
                    className={`flex h-11 w-11 items-center justify-center rounded-xl border transition-colors ${
                      isDragging
                        ? "border-sky-400/40 bg-sky-500/15 text-sky-300"
                        : "border-white/10 bg-white/[0.04] text-zinc-300 group-hover:border-white/20 group-hover:text-white"
                    }`}
                  >
                    {isUploading ? (
                      <Loader2 className="h-5 w-5 animate-spin text-sky-300" />
                    ) : isDragging ? (
                      <FileUp className="h-5 w-5" />
                    ) : (
                      <FileArchive className="h-5 w-5" />
                    )}
                  </div>

                  {isUploading ? (
                    <div className="space-y-1">
                      <p className="text-sm font-medium text-zinc-100">
                        LinkedIn verileri ayrıştırılıp indeksleniyor...
                      </p>
                      <p className="max-w-xs truncate font-mono text-xs text-zinc-400">
                        {uploadingFilename}
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-1">
                      <p className="text-sm font-medium text-zinc-100">
                        {isDragging
                          ? "Bırakın, arşiv hemen işlensin"
                          : "LinkedIn ZIP veya CSV dosyasını sürükleyin ya da seçin"}
                      </p>
                      <p className="text-xs text-zinc-500">
                        Eksik CSV dosyaları hata vermeden atlanır · SHA-256 ile
                        mükerrer kayıt korunur
                      </p>
                    </div>
                  )}
                </div>
              </motion.div>

              {/* Kısa Rehber ve Gizlilik Bilgisi */}
              <div className="space-y-2 rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 text-[11px] leading-relaxed text-zinc-400">
                <div className="flex items-start gap-2">
                  <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-400" />
                  <p>
                    <strong className="font-medium text-zinc-300">
                      Arşivi nereden alırsınız?
                    </strong>{" "}
                    LinkedIn → Ayarlar ve Gizlilik → Veri Gizliliği →
                    &ldquo;Verilerinizin bir kopyasını alın&rdquo;.
                  </p>
                </div>
                <div className="flex items-start gap-2">
                  <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                  <p>
                    Arşiv yalnızca yerel bilgisayarınızdaki{" "}
                    <code className="rounded bg-black/40 px-1 py-0.5 font-mono text-[10px] text-zinc-300">
                      ./data/linkedin
                    </code>{" "}
                    ve ChromaDB içinde işlenir.
                  </p>
                </div>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

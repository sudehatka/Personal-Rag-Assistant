"use client";

import { useRef, useState } from "react";
import { motion } from "framer-motion";
import { FileUp, Loader2, UploadCloud } from "lucide-react";
import { ALLOWED_EXTENSIONS, DEFAULT_CATEGORIES } from "@/lib/types";

interface UploadDropzoneProps {
  isUploading: boolean;
  uploadingFilename: string | null;
  onUploadFiles: (files: File[], category: string) => Promise<void>;
}

const CATEGORY_LABELS: Record<string, string> = {
  genel: "Genel",
  okul: "Okul",
  iş: "İş",
  kişisel: "Kişisel",
};

export function UploadDropzone({
  isUploading,
  uploadingFilename,
  onUploadFiles,
}: UploadDropzoneProps) {
  const [selectedCategory, setSelectedCategory] = useState<string>("genel");
  const [isDragging, setIsDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || isUploading) return;
    const files = Array.from(fileList);
    await onUploadFiles(files, selectedCategory);
    if (inputRef.current) {
      inputRef.current.value = "";
    }
  };

  return (
    <div className="space-y-2.5">
      {/* Kategori Seçici Haplar */}
      <div className="grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-white/[0.02] p-1">
        {DEFAULT_CATEGORIES.map((category) => {
          const active = selectedCategory === category;
          return (
            <button
              key={category}
              type="button"
              disabled={isUploading}
              onClick={() => setSelectedCategory(category)}
              className={`relative rounded-lg px-2 py-1 text-[11px] font-medium transition-colors ${
                active ? "text-zinc-950" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {active && (
                <motion.span
                  layoutId="upload-category-pill"
                  transition={{ type: "spring", stiffness: 420, damping: 32 }}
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

      {/* Sürükle-Bırak Alanı */}
      <motion.div
        whileHover={{ scale: isUploading ? 1 : 1.006 }}
        whileTap={{ scale: isUploading ? 1 : 0.994 }}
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
        className={`group relative cursor-pointer overflow-hidden rounded-xl border border-dashed p-4 text-center transition-all ${
          isDragging
            ? "border-zinc-200 bg-white/[0.07]"
            : "border-white/15 bg-white/[0.02] hover:border-white/30 hover:bg-white/[0.04]"
        } ${isUploading ? "pointer-events-none opacity-80" : ""}`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ALLOWED_EXTENSIONS.join(",")}
          className="hidden"
          onChange={(e) => void handleFiles(e.target.files)}
        />

        <div className="flex flex-col items-center gap-2">
          <div
            className={`flex h-9 w-9 items-center justify-center rounded-xl border transition-colors ${
              isDragging
                ? "border-white/30 bg-white/10 text-white"
                : "border-white/10 bg-white/[0.04] text-zinc-300 group-hover:border-white/20 group-hover:text-white"
            }`}
          >
            {isUploading ? (
              <Loader2 className="h-4 w-4 animate-spin text-zinc-200" />
            ) : isDragging ? (
              <FileUp className="h-4 w-4" />
            ) : (
              <UploadCloud className="h-4 w-4" />
            )}
          </div>

          {isUploading ? (
            <div className="space-y-0.5">
              <p className="text-xs font-medium text-zinc-200">
                İndeksleniyor...
              </p>
              <p className="max-w-[220px] truncate font-mono text-[11px] text-zinc-400">
                {uploadingFilename}
              </p>
            </div>
          ) : (
            <div className="space-y-0.5">
              <p className="text-xs font-medium text-zinc-200">
                {isDragging
                  ? "Bırakın, hemen indekslensin"
                  : "Dosya sürükle veya seç"}
              </p>
              <p className="font-mono text-[10px] tracking-wide text-zinc-500">
                PDF · TXT · MD · DOCX
              </p>
            </div>
          )}
        </div>
      </motion.div>
    </div>
  );
}

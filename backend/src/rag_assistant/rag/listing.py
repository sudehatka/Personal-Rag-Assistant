"""Envanter soruları: "masaüstümde hangi belgeler var?" gibi soruların doğrudan yanıtı.

Böyle sorular içerik değil liste ister. Benzerlik araması yalnızca birkaç parça getirebildiği için
eksik ve yanlış liste üretir; burada klasör diskten, diğer kaynaklar indeksten okunur (Routing).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rag_assistant.connectors.desktop import _is_ignored_dir
from rag_assistant.rag.text_utils import display_title, fold, fold_words, stem
from rag_assistant.schemas import SourceMetadata

_LIST_RE = re.compile(
    r"\b(?:hangi|neler|listele\w*|sırala|say|kaç|ne\s+var|neler\s+var)\b|\bgöster\w*", re.IGNORECASE
)
_ITEM_RE = re.compile(r"\b(?:belge|dosya|doküman|klasör|pdf|dizin)\w*|\bne(?:ler)?\s+var", re.I)
_DESKTOP_RE = re.compile(r"\b(?:masaüstü\w*|masa\s+üstü\w*|desktop\w*|bilgisayarım\w*)", re.I)
_DRIVE_RE = re.compile(r"\bdrive\w*", re.IGNORECASE)
_FOLDER_RE = re.compile(r"klasör", re.IGNORECASE)
# İçerik sorusu işaretleri: liste değil, belge içindeki bilgi isteniyor
_CONTENT_RE = re.compile(
    r"\b(?:yaz(?:ıyor|an|mış)|geç(?:iyor|en)|anlat|özet|bahsed|hakkında|ilgili|içerik|içeriğ|konu)\w*",
    re.IGNORECASE,
)
_PLURAL_ITEM_RE = re.compile(r"\b(?:belgeler|dosyalar|dokümanlar|klasörler|pdfler)\w*", re.I)
_HIDDEN = {"desktop.ini", "thumbs.db"}
_MAX_ITEMS = 40


@dataclass(slots=True)
class ListingReply:
    answer: str
    sources: list[SourceMetadata] = field(default_factory=list)


def _wants_listing(query: str) -> bool:
    if _CONTENT_RE.search(query) or not _LIST_RE.search(query) or not _ITEM_RE.search(query):
        return False
    # "final raporu dosyasını göster" tek dosya ister; "dosyaları göster" liste ister
    if re.search(r"göster", query, re.IGNORECASE) and not re.search(
        r"\b(?:hangi|neler|listele|ne\s+var|kaç)", query, re.IGNORECASE
    ):
        return bool(_PLURAL_ITEM_RE.search(query))
    return True


def _human_size(size: int) -> str:
    return f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024 else f"{max(1, size // 1024)} KB"


def _count_entries(folder: Path) -> int:
    try:
        return sum(1 for e in os.scandir(folder) if e.name.lower() not in _HIDDEN)
    except OSError:
        return 0


def _find_folder(query: str, roots: list[Path]) -> Path | None:
    """Soruda adı geçen alt klasörü bulur (en fazla üç seviye derinlikte)."""
    generic = {"masau", "klaso", "dosya", "belge", "hangi", "neler", "goste", "liste", "icind"}
    words = [w for w in fold_words(query) if stem(w) not in generic]
    text = " " + " ".join(words) + " "
    best: tuple[int, int, Path] | None = None
    for root in roots:
        for current, dirs, _ in os.walk(root):
            depth = len(Path(current).relative_to(root).parts)
            dirs[:] = [d for d in dirs if not d.startswith(".") and not _is_ignored_dir(d)]
            if depth >= 3:
                dirs[:] = []
                continue
            for name in dirs:
                name_words = " ".join(fold_words(name))
                if len(name_words) < 2 or f" {name_words}" not in text:
                    continue
                candidate = (len(name_words), -depth, Path(current) / name)
                if best is None or candidate[:2] > best[:2]:
                    best = candidate
    return best[2] if best else None


def _folder_source(folder: Path) -> SourceMetadata:
    return SourceMetadata(
        source_type="desktop",
        category="klasör",
        filename=folder.name,
        title=f"{folder.name} klasörü",
        upload_date=datetime.now(UTC).isoformat(),
        content_hash="",
        location=str(folder),
        snippet="Liste, klasörün şu anki içeriğinden okundu.",
    )


def _list_folder(folder: Path, *, only_folders: bool, only_ext: str | None) -> ListingReply:
    try:
        entries = sorted(folder.iterdir(), key=lambda p: fold(p.name))
    except OSError:
        return ListingReply(f"**{folder}** klasörü şu anda okunamıyor.")
    entries = [
        e for e in entries if not e.name.startswith(("~$", ".")) and e.name.lower() not in _HIDDEN
    ]
    folders = [e for e in entries if e.is_dir()]
    files = [e for e in entries if e.is_file() and e.suffix.lower() not in (".lnk", ".url")]
    shortcuts = sum(1 for e in entries if e.suffix.lower() in (".lnk", ".url"))
    if only_ext:
        files = [f for f in files if f.suffix.lower() == only_ext]

    lines = [f"**{folder.name}** klasöründe şunlar var: [1]"]
    if not only_folders:
        lines += ["", f"**Dosyalar ({len(files)})**", ""]
        for item in files[:_MAX_ITEMS]:
            info = item.stat()
            modified = datetime.fromtimestamp(info.st_mtime).strftime("%d.%m.%Y")
            lines.append(f"- {item.name} · {_human_size(info.st_size)} · {modified}")
        if len(files) > _MAX_ITEMS:
            lines.append(f"- … ve {len(files) - _MAX_ITEMS} dosya daha")
        if not files:
            lines.append("- Dosya yok")
    if not only_ext:
        lines += ["", f"**Klasörler ({len(folders)})**", ""]
        lines += [
            f"- {item.name} · {_count_entries(item)} öğe" for item in folders[:_MAX_ITEMS]
        ] or ["- Klasör yok"]
        if len(folders) > _MAX_ITEMS:
            lines.append(f"- … ve {len(folders) - _MAX_ITEMS} klasör daha")
        if shortcuts and not only_folders:
            lines += ["", f"Ayrıca {shortcuts} program kısayolu var."]
    return ListingReply("\n".join(lines), [_folder_source(folder)])


def _list_drive(vector_store: Any) -> ListingReply | None:
    if not hasattr(vector_store, "list_sources"):
        return None
    result = vector_store.list_sources(source_type="google_drive")
    if not result.sources:
        return ListingReply(
            "Google Drive'dan indekslenmiş belge yok. Önce Drive'ı bağlayıp senkronize etmelisin."
        )
    unique = list({s.filename: s for s in result.sources}.values())
    shown = unique[:25]
    file_ids = {
        str(d.metadata.get("content_hash")): str(d.metadata["drive_file_id"])
        for d in vector_store.get_documents_filtered(source_types=["google_drive"], category=None)
        if d.metadata.get("drive_file_id")
    }
    lines = [f"Google Drive'ından okunan **{len(unique)}** farklı dosya var. En yenileri:", ""]
    sources: list[SourceMetadata] = []
    for number, item in enumerate(shown, start=1):
        lines.append(f"{number}. {item.filename} · {item.upload_date[:10]} [{number}]")
        file_id = file_ids.get(item.content_hash)
        sources.append(
            SourceMetadata(
                source_type="google_drive",
                url=f"https://drive.google.com/open?id={file_id}" if file_id else None,
                category=item.category,
                filename=item.filename,
                title=display_title(item.filename),
                upload_date=item.upload_date,
                content_hash=item.content_hash,
            )
        )
    return ListingReply("\n".join(lines), sources)


def answer_listing(query: str, vector_store: Any, folders: list[str]) -> ListingReply | None:
    """Soru bir dosya/klasör listesi istiyorsa yanıtı, değilse None döner."""
    if not _wants_listing(query):
        return None
    if _DRIVE_RE.search(query) and not _DESKTOP_RE.search(query):
        return _list_drive(vector_store)
    roots = [Path(f) for f in folders if Path(f).is_dir()]
    if not roots:
        return None
    target = _find_folder(query, roots)
    if target is None and not _DESKTOP_RE.search(query):
        return None
    only_folders = (
        bool(_FOLDER_RE.search(query))
        and target is None
        and not re.search(r"\b(?:belge|dosya|pdf)", query, re.IGNORECASE)
    )
    ext = ".pdf" if re.search(r"\bpdf", query, re.IGNORECASE) else None
    return _list_folder(target or roots[0], only_folders=only_folders, only_ext=ext)

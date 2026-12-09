"""LinkedIn Veri Arşivi (ZIP ve CSV) için modüler RAG connector implementasyonu.

LinkedIn 'Verilerimi İndir' çıktısındaki ZIP arşivini veya tekil CSV dosyalarını
esnek şekilde ayrıştırarak LLM'in kolay anlayacağı yapılandırılmış metin bloklarına
ve standart metadata içeren LangChain Document nesnelerine dönüştürür.
"""

from __future__ import annotations

import csv
import io
import logging
import zipfile
from pathlib import Path
from typing import Any

from rag_assistant.connectors.base import BaseConnector, ParsedContent, RawRecord

logger = logging.getLogger(__name__)

LINKEDIN_SUPPORTED_EXTENSIONS: tuple[str, ...] = (".zip", ".csv")
LINKEDIN_DEFAULT_CATEGORY = "iş"


def _decode_bytes(raw_bytes: bytes) -> str:
    """CSV içeriğini Türkçe karakter desteğiyle güvenle metne çözer."""
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _clean(value: Any) -> str:
    """CSV hücre değerini temizler."""
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(v).strip() for v in value if str(v).strip())
    return str(value).strip()


def _parse_csv_rows(text: str) -> list[dict[str, str]]:
    """LinkedIn CSV dosyalarını (Connections.csv ön not satırları dahil) DictReader ile ayrıştırır."""
    lines = text.splitlines()
    if not lines:
        return []

    # LinkedIn'in Connections.csv dosyası ilk satırlarda "Notes:" açıklaması ve boş satır içerir.
    start_idx = 0
    first_non_empty = next(
        (
            (i, line.strip().strip('"').strip("'").lower())
            for i, line in enumerate(lines[:5])
            if line.strip()
        ),
        None,
    )
    if first_non_empty and first_non_empty[1].startswith("notes:"):
        # Notes bloğundan sonraki boş satırı geçip gerçek CSV başlık satırına ilerle
        idx = first_non_empty[0] + 1
        while idx < len(lines) and lines[idx].strip():
            idx += 1
        while idx < len(lines) and not lines[idx].strip():
            idx += 1
        start_idx = idx
    else:
        for idx, line in enumerate(lines[:10]):
            stripped = line.strip()
            if not stripped:
                continue
            unquoted = stripped.strip('"').strip("'").lower()
            if unquoted.startswith("notes:") or unquoted.startswith("when exporting"):
                continue
            start_idx = idx
            break

    trimmed_text = "\n".join(lines[start_idx:])
    reader = csv.DictReader(io.StringIO(trimmed_text))
    if not reader.fieldnames:
        return []

    rows: list[dict[str, str]] = []
    for raw_row in reader:
        if not raw_row:
            continue
        cleaned_row: dict[str, str] = {}
        has_content = False
        for key, val in raw_row.items():
            if key is None:
                continue
            k = key.strip()
            v = _clean(val)
            cleaned_row[k] = v
            if v:
                has_content = True
        if has_content:
            rows.append(cleaned_row)

    return rows


def _pick(row: dict[str, str], *candidates: str) -> str:
    """Büyük/küçük harf duyarsız şekilde aday sütunlardan ilk dolu değeri döner."""
    lower_map = {k.lower(): v for k, v in row.items()}
    for name in candidates:
        val = lower_map.get(name.lower(), "").strip()
        if val:
            return val
    return ""


class LinkedInConnector(BaseConnector):
    """LinkedIn ZIP arşivi veya tekil CSV dosyalarını okuyup RAG Document nesnelerine çevirir."""

    source_type: str = "linkedin"
    supported_extensions: tuple[str, ...] = LINKEDIN_SUPPORTED_EXTENSIONS

    def fetch(
        self,
        file_path: str | Path,
        category: str | None = None,
        filename: str | None = None,
        content_hash: str | None = None,
        upload_date: str | None = None,
    ) -> list[RawRecord]:
        """Yerel disktaki LinkedIn ZIP veya CSV dosyasını okur ve RawRecord üretir."""
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Dosya bulunamadı: {path}")

        extension = path.suffix.lower()
        if extension not in self.supported_extensions:
            supported = ", ".join(self.supported_extensions)
            raise ValueError(
                f"Desteklenmeyen LinkedIn dosya uzantısı: '{extension}'. Desteklenenler: {supported}"
            )

        raw_bytes = path.read_bytes()
        if not raw_bytes:
            raise ValueError("Yüklenen LinkedIn dosyası boş.")

        resolved_category = (category or "").strip() or LINKEDIN_DEFAULT_CATEGORY
        resolved_filename = (filename or path.name).strip()
        resolved_hash = content_hash or self.compute_sha256(raw_bytes)
        resolved_date = upload_date or self.utc_now_iso()

        return [
            RawRecord(
                payload=raw_bytes,
                filename=resolved_filename,
                category=resolved_category,
                content_hash=resolved_hash,
                upload_date=resolved_date,
                extra_metadata={"extension": extension},
            )
        ]

    def parse(self, raw_records: list[RawRecord]) -> list[ParsedContent]:
        """ZIP arşivi veya tekil CSV içindeki tüm uygun LinkedIn tablolarını metne çevirir."""
        parsed_items: list[ParsedContent] = []

        for record in raw_records:
            raw_bytes: bytes = record.payload
            extension = str(record.extra_metadata.get("extension", "")).lower()

            if extension == ".zip":
                parsed_items.extend(self._parse_zip(record, raw_bytes))
            elif extension == ".csv":
                parsed_items.extend(
                    self._parse_csv_entry(record, Path(record.filename).name, raw_bytes)
                )
            else:
                raise ValueError(f"Ayrıştırılamayan LinkedIn dosya türü: {extension}")

        if not parsed_items:
            raise ValueError(
                "LinkedIn arşivinden indekslenebilir CSV verisi çıkarılamadı. "
                "Lütfen geçerli bir LinkedIn 'Verilerimi İndir' ZIP veya CSV dosyası yükleyin."
            )

        return parsed_items

    def _parse_zip(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """ZIP arşivi içindeki tüm CSV dosyalarını eksik dosya hatası vermeden tarar."""
        try:
            archive = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("Geçersiz veya bozuk ZIP arşivi.") from exc

        items: list[ParsedContent] = []
        with archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                member_name = member.filename
                if "__MACOSX" in member_name or Path(member_name).name.startswith("._"):
                    continue
                if not member_name.lower().endswith(".csv"):
                    continue

                try:
                    csv_bytes = archive.read(member)
                except Exception:
                    logger.warning(
                        "LinkedIn arşivinde dosya atlandı: %s", member_name, exc_info=True
                    )
                    continue

                if not csv_bytes.strip():
                    continue

                csv_basename = Path(member_name).name
                items.extend(self._parse_csv_entry(record, csv_basename, csv_bytes))

        return items

    def _parse_csv_entry(
        self,
        record: RawRecord,
        csv_basename: str,
        csv_bytes: bytes,
    ) -> list[ParsedContent]:
        """Tek bir LinkedIn CSV dosyasını içeriğine uygun anlamlı metin bloklarına dönüştürür."""
        decoded = _decode_bytes(csv_bytes)
        rows = _parse_csv_rows(decoded)
        if not rows:
            return []

        normalized = csv_basename.lower().strip()
        section_name, blocks = self._format_rows_by_type(normalized, csv_basename, rows)

        parsed: list[ParsedContent] = []
        for block in blocks:
            cleaned_block = block.strip()
            if not cleaned_block:
                continue
            parsed.append(
                ParsedContent(
                    text=cleaned_block,
                    filename=record.filename,
                    category=record.category,
                    content_hash=record.content_hash,
                    upload_date=record.upload_date,
                    extra_metadata={
                        **record.extra_metadata,
                        "linkedin_section": section_name,
                        "csv_file": csv_basename,
                    },
                )
            )
        return parsed

    def _format_rows_by_type(
        self,
        normalized_name: str,
        original_name: str,
        rows: list[dict[str, str]],
    ) -> tuple[str, list[str]]:
        """CSV dosya adına göre özel veya genel formatlayıcıyı uygular."""
        if normalized_name == "profile.csv":
            return "profile", self._format_profile(rows)
        if normalized_name == "positions.csv":
            return "positions", self._format_positions(rows)
        if normalized_name == "education.csv":
            return "education", self._format_education(rows)
        if normalized_name == "skills.csv":
            return "skills", self._format_skills(rows)
        if normalized_name == "connections.csv":
            return "connections", self._format_connections(rows)
        if normalized_name == "messages.csv":
            return "messages", self._format_messages(rows)
        if normalized_name == "shares.csv":
            return "shares", self._format_shares(rows)
        if "recommendations" in normalized_name:
            return "recommendations", self._format_recommendations(rows, original_name)
        if normalized_name == "invitations.csv":
            return "invitations", self._format_invitations(rows)

        section = Path(original_name).stem.lower()
        return section, self._format_generic(rows, original_name)

    @staticmethod
    def _format_profile(rows: list[dict[str, str]]) -> list[str]:
        blocks: list[str] = []
        for row in rows:
            full_name = " ".join(
                part
                for part in (
                    _pick(row, "First Name", "Ad"),
                    _pick(row, "Last Name", "Soyad"),
                )
                if part
            )
            headline = _pick(row, "Headline", "Başlık")
            summary = _pick(row, "Summary", "Özet")
            industry = _pick(row, "Industry", "Sektör")
            location = _pick(row, "Geo Location", "Location", "Konum")
            websites = _pick(row, "Websites", "Twitter Handles")

            lines = ["[LinkedIn Profil Özeti]"]
            if full_name:
                lines.append(f"Ad Soyad: {full_name}")
            if headline:
                lines.append(f"Unvan / Başlık: {headline}")
            if industry:
                lines.append(f"Sektör: {industry}")
            if location:
                lines.append(f"Konum: {location}")
            if websites:
                lines.append(f"Bağlantılar: {websites}")
            if summary:
                lines.append(f"Hakkında / Özet:\n{summary}")

            if len(lines) > 1:
                blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_positions(rows: list[dict[str, str]]) -> list[str]:
        blocks: list[str] = []
        for row in rows:
            company = _pick(row, "Company Name", "Şirket Adı", "Company")
            title = _pick(row, "Title", "Pozisyon", "Unvan")
            started = _pick(row, "Started On", "Start Date", "Başlangıç")
            finished = _pick(row, "Finished On", "End Date", "Bitiş") or "Devam Ediyor"
            location = _pick(row, "Location", "Konum")
            description = _pick(row, "Description", "Açıklama")

            lines = ["[LinkedIn İş Deneyimi]"]
            if title or company:
                lines.append(f"Pozisyon: {title or 'Belirtilmemiş'} @ {company or 'Belirtilmemiş'}")
            if started:
                lines.append(f"Tarih Aralığı: {started} - {finished}")
            if location:
                lines.append(f"Konum: {location}")
            if description:
                lines.append(f"Açıklama: {description}")

            if len(lines) > 1:
                blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_education(rows: list[dict[str, str]]) -> list[str]:
        blocks: list[str] = []
        for row in rows:
            school = _pick(row, "School Name", "Okul Adı", "School")
            degree = _pick(row, "Degree Name", "Derece", "Degree")
            started = _pick(row, "Start Date", "Started On")
            ended = _pick(row, "End Date", "Finished On")
            notes = _pick(row, "Notes", "Activities", "Aktiviteler")

            lines = ["[LinkedIn Eğitim Bilgisi]"]
            if school:
                lines.append(f"Okul: {school}")
            if degree:
                lines.append(f"Bölüm / Derece: {degree}")
            if started or ended:
                lines.append(f"Tarih: {started or '?'} - {ended or 'Devam'}")
            if notes:
                lines.append(f"Notlar / Aktiviteler: {notes}")

            if len(lines) > 1:
                blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_skills(rows: list[dict[str, str]]) -> list[str]:
        skills: list[str] = []
        for row in rows:
            skill = _pick(row, "Name", "Skill", "Yetenek")
            if not skill:
                first_val = next((v for v in row.values() if v), "")
                skill = first_val
            if skill:
                skills.append(skill)

        if not skills:
            return []
        return [f"[LinkedIn Yetenekler]\nKayıtlı yetenekler: {', '.join(skills)}"]

    @staticmethod
    def _format_connections(rows: list[dict[str, str]]) -> list[str]:
        entries: list[str] = []
        for row in rows:
            full_name = " ".join(
                part
                for part in (
                    _pick(row, "First Name", "Ad"),
                    _pick(row, "Last Name", "Soyad"),
                )
                if part
            )
            company = _pick(row, "Company", "Şirket")
            position = _pick(row, "Position", "Pozisyon")
            email = _pick(row, "Email Address", "E-posta")
            connected_on = _pick(row, "Connected On", "Bağlantı Tarihi")

            parts: list[str] = []
            if full_name:
                parts.append(full_name)
            if position and company:
                parts.append(f"{position} @ {company}")
            elif company:
                parts.append(company)
            elif position:
                parts.append(position)
            if email:
                parts.append(f"E-posta: {email}")
            if connected_on:
                parts.append(f"Bağlantı Tarihi: {connected_on}")

            if parts:
                entries.append("- " + " | ".join(parts))

        if not entries:
            return []

        # Bağlantıları 12'şer kişilik okunabilir bloklara grupla
        batch_size = 12
        blocks: list[str] = []
        for i in range(0, len(entries), batch_size):
            chunk_lines = entries[i : i + batch_size]
            blocks.append("[LinkedIn Bağlantıları]\n" + "\n".join(chunk_lines))
        return blocks

    @staticmethod
    def _format_messages(rows: list[dict[str, str]]) -> list[str]:
        blocks: list[str] = []
        for row in rows:
            sender = _pick(row, "FROM", "From", "Gönderen")
            recipient = _pick(row, "TO", "To", "Alıcı")
            date = _pick(row, "DATE", "Date", "Tarih")
            subject = _pick(row, "SUBJECT", "Subject", "Konu")
            content = _pick(row, "CONTENT", "Content", "Message", "İçerik")

            if not content and not subject:
                continue

            lines = ["[LinkedIn Mesaj Kaydı]"]
            if date:
                lines.append(f"Tarih: {date}")
            if sender or recipient:
                lines.append(
                    f"Gönderen: {sender or 'Bilinmiyor'} -> Alıcı: {recipient or 'Bilinmiyor'}"
                )
            if subject:
                lines.append(f"Konu: {subject}")
            if content:
                lines.append(f"Mesaj: {content}")

            blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_shares(rows: list[dict[str, str]]) -> list[str]:
        blocks: list[str] = []
        for row in rows:
            date = _pick(row, "Date", "Tarih")
            commentary = _pick(row, "ShareCommentary", "Commentary", "Content", "Text")
            link = _pick(row, "ShareLink", "SharedUrl", "URL")

            if not commentary and not link:
                continue

            lines = ["[LinkedIn Paylaşımı]"]
            if date:
                lines.append(f"Tarih: {date}")
            if commentary:
                lines.append(f"Paylaşım Metni: {commentary}")
            if link:
                lines.append(f"Bağlantı: {link}")

            blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_recommendations(
        rows: list[dict[str, str]],
        original_name: str,
    ) -> list[str]:
        direction = "Alınan Tavsiye" if "received" in original_name.lower() else "Verilen Tavsiye"
        blocks: list[str] = []
        for row in rows:
            person = " ".join(
                part
                for part in (
                    _pick(row, "First Name", "Ad"),
                    _pick(row, "Last Name", "Soyad"),
                )
                if part
            )
            company = _pick(row, "Company", "Şirket")
            job_title = _pick(row, "Job Title", "Title", "Unvan")
            created = _pick(row, "Creation Date", "Date", "Tarih")
            text = _pick(row, "Text", "Recommendation", "Metin")

            if not text and not person:
                continue

            lines = [f"[LinkedIn {direction}]"]
            if person:
                meta_role = " · ".join(p for p in (job_title, company) if p)
                lines.append(f"Kişi: {person}" + (f" ({meta_role})" if meta_role else ""))
            if created:
                lines.append(f"Tarih: {created}")
            if text:
                lines.append(f"Tavsiye Metni: {text}")

            blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_invitations(rows: list[dict[str, str]]) -> list[str]:
        blocks: list[str] = []
        for row in rows:
            sender = _pick(row, "From", "FROM", "Gönderen")
            recipient = _pick(row, "To", "TO", "Alıcı")
            sent_at = _pick(row, "Sent At", "Date", "Tarih")
            direction = _pick(row, "Direction", "Yön")
            message = _pick(row, "Message", "Mesaj")

            if not sender and not recipient and not message:
                continue

            lines = ["[LinkedIn Davetiye]"]
            if sent_at:
                lines.append(f"Tarih: {sent_at}")
            if direction:
                lines.append(f"Yön: {direction}")
            if sender or recipient:
                lines.append(f"Gönderen: {sender or '?'} -> Alıcı: {recipient or '?'}")
            if message:
                lines.append(f"Davet Mesajı: {message}")

            blocks.append("\n".join(lines))
        return blocks

    @staticmethod
    def _format_generic(
        rows: list[dict[str, str]],
        original_name: str,
    ) -> list[str]:
        """Özel eşleşmesi olmayan diğer LinkedIn CSV dosyalarını esnek biçimde metne çevirir."""
        label = Path(original_name).stem.replace("_", " ").strip() or "Veri"
        entries: list[str] = []
        for row in rows:
            pairs = [f"{k}: {v}" for k, v in row.items() if v]
            if pairs:
                entries.append("- " + " | ".join(pairs))

        if not entries:
            return []

        batch_size = 10
        blocks: list[str] = []
        for i in range(0, len(entries), batch_size):
            blocks.append(f"[LinkedIn {label}]\n" + "\n".join(entries[i : i + batch_size]))
        return blocks

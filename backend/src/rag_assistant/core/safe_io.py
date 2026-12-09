"""Yerel JSON depolarında bozuk dosyaları veri kaybı olmadan ele almak için yardımcılar."""

from __future__ import annotations

import filecmp
import logging
import shutil
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def quarantine_corrupt_file(path: Path) -> Path | None:
    """Okunamayan dosyayı silmek/ezmek yerine zaman damgalı bir yedeğe kopyalar.

    Depolar bozuk dosyada boş liste döndürüp sonraki yazmada dosyayı ezerse tüm geçmiş
    sessizce kaybolur. Yedek, kullanıcının veriyi elle kurtarabilmesini sağlar.

    Aynı içerikli yedek zaten varsa yenisi oluşturulmaz (bozuk dosya sık okunduğunda
    diski yedekle doldurmamak için). Yedek alınamazsa None döner; hata loglanır ve
    çağıran akış bozulmaz.
    """
    try:
        for existing in path.parent.glob(f"{path.name}.corrupt-*"):
            if filecmp.cmp(path, existing, shallow=False):
                return existing
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.corrupt-{stamp}")
        shutil.copy2(path, backup)
    except OSError:
        logger.exception("Bozuk dosya yedeklenemedi: %s", path)
        return None
    logger.error("Bozuk dosya okunamadı, yedeği alındı: %s -> %s", path, backup)
    return backup

/** Kaynak işaretleri ([1], [2]) cevabın denetimi için üretilir; okuyana gösterilmez. */
export function hideCitationMarkers(text: string): string {
  return text
    .replace(/(^|[ \t)\]])\[\d+(?:\s*,\s*\d+)*\](?:\[\d+\])*/gm, (_, before: string) =>
      before === ")" || before === "]" ? before : ""
    )
    .replace(/[ \t]+\[[\d,\s]*$/, "") // akış sırasında yarım kalan işaret
    .replace(/[ \t]+([.,;:!?])(?=\s|$)/gm, "$1");
}

/**
 * Modelden düzensiz aralıklarla gelen metni sabit bir akışla gösterir.
 * Hız, bekleyen metin miktarına göre ayarlanır; böylece metin ne donar ne de topluca belirir.
 */
export function createSmoothReveal(onShow: (visible: string) => void) {
  let target = "";
  let shown = 0;
  let speed = 0;
  let ended = false;
  let frame: number | null = null;
  let last = 0;
  let resolveEnd: (() => void) | null = null;

  const step = (now: number) => {
    frame = null;
    const dt = Math.min(1.5, last ? (now - last) / 1000 : 0.016);
    last = now;
    const backlog = target.length - shown;
    if (backlog > 0) {
      const wanted = ended
        ? Math.max(90, speed, backlog / 0.7)
        : Math.max(8, backlog / 0.8);
      speed += (wanted - speed) * Math.min(1, dt * 4); // ani hız değişimini yumuşatır
      const before = Math.floor(shown);
      shown = Math.min(target.length, shown + speed * dt);
      if (Math.floor(shown) !== before) onShow(target.slice(0, Math.floor(shown)));
    }
    if (shown < target.length) schedule();
    else {
      last = 0;
      if (ended) resolveEnd?.();
    }
  };
  const schedule = () => {
    if (frame === null) frame = window.requestAnimationFrame(step);
  };

  return {
    push(raw: string) {
      const next = hideCitationMarkers(raw);
      // Gösterilen kısım geri alınmaz; işaret temizliği yalnızca henüz görünmeyen ucu etkiler
      target = next;
      shown = Math.min(shown, target.length);
      schedule();
    },
    /** Akış bitti: kalan metni kısa sürede tamamlar. */
    finish(): Promise<void> {
      ended = true;
      if (shown >= target.length || document.hidden) return Promise.resolve();
      return new Promise((resolve) => {
        const done = () => {
          window.clearTimeout(limit);
          resolve();
        };
        const limit = window.setTimeout(done, 2500); // sekme gizlenirse bekletmez
        resolveEnd = done;
        schedule();
      });
    },
    cancel() {
      if (frame !== null) window.cancelAnimationFrame(frame);
      frame = null;
    },
  };
}

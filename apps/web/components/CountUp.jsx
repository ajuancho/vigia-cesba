'use client';

import { useEffect, useRef, useState } from 'react';

/** Número que cuenta de 0 al valor al entrar en viewport. Tabular, respeta reduced-motion. */
export default function CountUp({ value, duration = 900, format = (n) => n.toLocaleString('es-AR') }) {
  const [display, setDisplay] = useState(0);
  const ref = useRef(null);
  const started = useRef(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || value == null) return;
    // 0 suele ser el estado inicial mientras cargan los datos: no gastar la animación.
    if (value === 0) {
      setDisplay(0);
      return;
    }
    // Si ya animó (p. ej. con el 0 inicial, antes de que llegaran los datos),
    // un valor nuevo se muestra directo: el observer no vuelve a dispararse.
    if (
      started.current ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.visibilityState === 'hidden'
    ) {
      setDisplay(value);
      return;
    }
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting || started.current) return;
        started.current = true;
        obs.disconnect();
        const t0 = performance.now();
        const tick = (t) => {
          const p = Math.min((t - t0) / duration, 1);
          const eased = 1 - Math.pow(1 - p, 3); // ease-out cubic
          setDisplay(Math.round(value * eased));
          if (p < 1) requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      },
      { threshold: 0.3 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [value, duration]);

  return <span ref={ref}>{format(display)}</span>;
}

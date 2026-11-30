import { useId } from "react";
import { ISO_PATHS, LOGO_VIEWBOX, WORDMARK_PATHS } from "../assets/logoPaths";

/**
 * Logo horizontal de Facimex.
 * - "original": iso con degradé celeste → azul y logotipo azul #07205d (sobre fondos claros).
 * - "negativo": todo blanco (sobre fondos oscuros o colores institucionales).
 * Regla del manual: nunca la versión original sobre oscuros ni la blanca sobre claros.
 */
export function Logo({ variant, className }: { variant: "original" | "negativo"; className?: string }) {
  const gid = useId().replace(/:/g, "");
  const iso = variant === "original" ? `url(#${gid})` : "#ffffff";
  const word = variant === "original" ? "#07205d" : "#ffffff";
  return (
    <svg className={className} viewBox={LOGO_VIEWBOX} role="img" aria-label="Facimex">
      {variant === "original" && (
        <defs>
          <linearGradient id={gid} x1="0" y1="0" x2="134" y2="154" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#0ca6ff" />
            <stop offset="1" stopColor="#07205d" />
          </linearGradient>
        </defs>
      )}
      {ISO_PATHS.map((d, i) => (
        <path key={`i${i}`} d={d} fill={iso} />
      ))}
      {WORDMARK_PATHS.map((d, i) => (
        <path key={`w${i}`} d={d} fill={word} />
      ))}
    </svg>
  );
}

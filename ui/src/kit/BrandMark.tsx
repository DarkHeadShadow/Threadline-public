import { useId } from 'react';

// Threadline mark (assets/brand). The line takes the theme's text colour and the dots switch to the
// deeper light-background palette under [data-kind="light"] (see tokens.css), so one inline SVG fits
// every theme. Below 32 px the simplified "small" geometry is used, as the brand guide requires.
export function BrandMark({ size = 24, title }: { size?: number; title?: string }) {
  const gradient = `tl-msgr-${useId().replace(/:/g, '')}`;
  const small = size <= 32;
  return (
    <svg className="tl-mark" viewBox="0 0 64 64" width={size} height={size} role={title ? 'img' : undefined} aria-label={title} aria-hidden={title ? undefined : true} focusable="false">
      <defs>
        <linearGradient id={gradient} x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#0099FF" />
          <stop offset="0.6" stopColor="#A033FF" />
          <stop offset="1" stopColor="#FF5280" />
        </linearGradient>
      </defs>
      {small ? (
        <>
          <g className="tl-mark-line" fill="none" strokeWidth="8" strokeLinecap="round"><path d="M12 18 H52" /><path d="M32 18 V50" /></g>
          <circle cx="11" cy="18" r="8" fill={`url(#${gradient})`} />
          <circle className="tl-dot-wa" cx="32" cy="18" r="8" />
          <circle className="tl-dot-tg" cx="53" cy="18" r="8" />
          <circle className="tl-dot-vb" cx="32" cy="52" r="8" />
        </>
      ) : (
        <>
          <g className="tl-mark-line" fill="none" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 18 H52" /><path d="M32 18 V44 C32 51 36 55 44 55" /></g>
          <circle cx="12" cy="18" r="5.5" fill={`url(#${gradient})`} />
          <circle className="tl-dot-wa" cx="32" cy="18" r="5.5" />
          <circle className="tl-dot-tg" cx="52" cy="18" r="5.5" />
          <circle className="tl-dot-vb" cx="50" cy="55" r="5.5" />
        </>
      )}
    </svg>
  );
}

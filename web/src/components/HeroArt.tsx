// Decorative, animated cartographic SVG for the right side of the Overview hero. Purely visual.

type Variant = 'combined' | 'roads' | 'contours' | 'ripples';

type Junction = {
  cx: number;
  cy: number;
  warm?: boolean;
  delay: number;
};

const ROADS = [
  { d: 'M10 240 C95 235 160 220 230 210 C295 200 325 160 375 135 C425 110 480 95 535 105', warmDot: true },
  { d: 'M195 15 C215 85 215 150 230 210 C248 275 305 295 355 315 C405 335 465 360 525 395', warmDot: false },
  { d: 'M40 80 C120 120 175 165 230 210 C285 255 270 345 245 425', warmDot: false },
  { d: 'M340 15 C365 65 365 100 375 135 C390 190 365 255 355 315 C348 360 365 395 395 428', warmDot: false },
  { d: 'M30 355 C130 335 245 340 355 315 C430 298 485 270 535 235', warmDot: false },
  { d: 'M95 45 C195 75 295 105 375 135 C445 160 490 175 535 170', warmDot: false },
];

const CONTOURS = Array.from({ length: 13 }, (_, i) => {
  const y = 34 + i * 31;
  const amp = 14 + (i % 4) * 7;
  const shift = (i % 2 === 0 ? 1 : -1) * amp;
  return `M0 ${y} Q68 ${y - shift} 135 ${y} T270 ${y} T405 ${y} T540 ${y}`;
});

const JUNCTIONS: Junction[] = [
  { cx: 230, cy: 210, warm: true, delay: 0.4 },
  { cx: 375, cy: 135, delay: 2.2 },
  { cx: 355, cy: 315, delay: 3.8 },
];

const RING_RADII = [22, 42, 64, 88];
const SOLO_RINGS = [60, 100, 140, 180, 220, 260];

const CSS = `
.hero-road-draw {
  stroke-dasharray: 1.06 1.06;
  animation: hero-road-draw 11s ease-in-out infinite;
}
.hero-contour-draw {
  stroke-dasharray: 1.06 1.06;
  animation: hero-contour-draw 14s ease-in-out infinite;
}
@keyframes hero-road-draw {
  0% { stroke-dashoffset: 1.06; opacity: 0; }
  38% { stroke-dashoffset: 0; opacity: 0.85; }
  74% { stroke-dashoffset: 0; opacity: 0.85; }
  100% { stroke-dashoffset: -1.06; opacity: 0; }
}
@keyframes hero-contour-draw {
  0% { stroke-dashoffset: 1.06; opacity: 0; }
  32% { stroke-dashoffset: 0; opacity: 0.34; }
  68% { stroke-dashoffset: 0; opacity: 0.34; }
  100% { stroke-dashoffset: -1.06; opacity: 0; }
}
.hero-ripple-ring {
  transform-origin: 0 0;
  animation: hero-ripple 6.4s cubic-bezier(0.22, 1, 0.36, 1) infinite;
}
@keyframes hero-ripple {
  0% { transform: scale(0.1); opacity: 0; }
  14% { opacity: 0.55; }
  100% { transform: scale(1); opacity: 0; }
}
@media (hover: none) and (pointer: coarse) {
  .hero-art-root { display: none !important; }
}
@media (prefers-reduced-motion: reduce) {
  .hero-road-draw {
    animation: none !important;
    stroke-dasharray: none !important;
    stroke-dashoffset: 0 !important;
    opacity: 0.45 !important;
  }
  .hero-contour-draw {
    animation: none !important;
    stroke-dasharray: none !important;
    stroke-dashoffset: 0 !important;
    opacity: 0.25 !important;
  }
  .hero-ripple-ring,
  .hero-dot {
    animation: none !important;
    display: none !important;
  }
}
`;

export function HeroArt({ variant = 'combined' }: { variant?: Variant }) {
  const mask = 'linear-gradient(to right, transparent 0%, rgba(0, 0, 0, 0.28) 26%, black 56%)';
  const showContours = variant === 'combined' || variant === 'contours';
  const showRoads = variant === 'combined' || variant === 'roads';
  const showRipples = variant === 'combined' || variant === 'ripples';

  return (
    <div
      aria-hidden
      className="hero-art-root pointer-events-none absolute inset-y-0 right-0 hidden w-[38%] overflow-hidden xl:block 2xl:w-[42%]"
      style={{ maskImage: mask, WebkitMaskImage: mask }}
    >
      <style>{CSS}</style>
      <svg
        viewBox="0 0 540 440"
        preserveAspectRatio="xMidYMid slice"
        className="h-full w-full"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {showContours && (
          <g stroke="#7b8595">
            {CONTOURS.map((d, i) => (
              <g key={`contour-${i}`}>
                <path d={d} stroke="#e4e1da" strokeWidth={0.9} opacity={0.55} />
                <path
                  d={d}
                  pathLength={1}
                  className="hero-contour-draw"
                  strokeWidth={1.05}
                  style={{ animationDelay: `${i * 0.28}s` }}
                />
              </g>
            ))}
          </g>
        )}

        {showRoads && (
          <g>
            {ROADS.map((road, i) => {
              const stroke = i % 2 === 0 ? '#1f5f8b' : '#164766';
              const dotFill = road.warmDot ? '#dd8452' : '#1f5f8b';
              const haloFill = road.warmDot ? '#fbefe4' : '#e7f0f7';
              return (
                <g key={`road-${i}`}>
                  <path d={road.d} stroke="#1f5f8b" strokeWidth={1.2} opacity={0.14} />
                  <path
                    id={`hero-road-${i}`}
                    d={road.d}
                    pathLength={1}
                    stroke={stroke}
                    strokeWidth={1.65}
                    className="hero-road-draw"
                    style={{ animationDelay: `${i * 0.75}s` }}
                  />
                  <g className="hero-dot">
                    <circle r={6} fill={haloFill} opacity={0.85}>
                      <animateMotion dur={`${9.5 + i * 1.1}s`} begin={`${i * 0.9}s`} repeatCount="indefinite">
                        <mpath href={`#hero-road-${i}`} />
                      </animateMotion>
                    </circle>
                    <circle r={2.7} fill={dotFill}>
                      <animateMotion dur={`${9.5 + i * 1.1}s`} begin={`${i * 0.9}s`} repeatCount="indefinite">
                        <mpath href={`#hero-road-${i}`} />
                      </animateMotion>
                    </circle>
                  </g>
                </g>
              );
            })}
          </g>
        )}

        {showRipples && variant === 'ripples' && (
          <g transform="translate(270, 220)" stroke="#1f5f8b">
            {SOLO_RINGS.map((r, i) => (
              <circle
                key={`solo-ring-${i}`}
                cx={0}
                cy={0}
                r={r}
                strokeWidth={1.25}
                className="hero-ripple-ring"
                style={{ animationDelay: `${i * 0.9}s` }}
              />
            ))}
          </g>
        )}

        {showRipples && variant === 'combined' && (
          <g>
            {JUNCTIONS.map((j, jIdx) => (
              <g key={`junction-${jIdx}`} transform={`translate(${j.cx}, ${j.cy})`}>
                {RING_RADII.map((r, rIdx) => (
                  <circle
                    key={`ring-${jIdx}-${rIdx}`}
                    cx={0}
                    cy={0}
                    r={r}
                    stroke={j.warm && rIdx === 0 ? '#9a4b12' : '#1f5f8b'}
                    strokeWidth={rIdx === 0 ? 1.4 : 1.1}
                    className="hero-ripple-ring"
                    style={{ animationDelay: `${j.delay + rIdx * 0.75}s` }}
                  />
                ))}
                <circle cx={0} cy={0} r={4.5} fill={j.warm ? '#fbefe4' : '#e7f0f7'} opacity={0.9} />
                <circle cx={0} cy={0} r={2.3} fill={j.warm ? '#9a4b12' : '#1f5f8b'} opacity={0.8} />
              </g>
            ))}
          </g>
        )}
      </svg>
    </div>
  );
}

import type { ButtonHTMLAttributes } from 'react'

export type CoreOrbState = 'idle' | 'armed' | 'listening' | 'thinking' | 'speaking' | 'stopped'

const STATE_CODE: Record<CoreOrbState, string> = {
  idle: 'STANDBY',
  armed: 'WAKE ARMED',
  listening: 'LISTENING',
  thinking: 'SYNTHESIZING',
  speaking: 'SPEAKING',
  stopped: 'LOCKOUT',
}

const COMPASS_TICKS = Array.from({ length: 72 }, (_, idx) => ({
  angle: idx * 5,
  major: idx % 6 === 0,
  mid: idx % 3 === 0,
  key: idx,
}))

const EQ_BARS = [0.42, 0.78, 0.56, 1, 0.64, 0.88, 0.5, 0.72, 0.38]

export function JarvisCoreOrb({
  state,
  size = 380,
  paused = false,
  caption,
  onClick,
  ariaLabel,
  ...rest
}: {
  state: CoreOrbState
  size?: number
  paused?: boolean
  caption?: string
  onClick?: () => void
  ariaLabel?: string
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'>) {
  return (
    <button
      type="button"
      className={`jarvis-sphere state-${state}${paused ? ' motion-paused' : ''}`}
      style={{ width: size, height: size }}
      onClick={onClick}
      aria-label={ariaLabel ?? `M.A.R.S core: ${STATE_CODE[state]}`}
      {...rest}
    >
      {/* True 3D perspective gyroscopic wireframe rings */}
      <span className="gyro-stage" aria-hidden="true">
        <span className="gyro-ring gyro-a" />
        <span className="gyro-ring gyro-b" />
        <span className="gyro-ring gyro-c" />
        <span className="gyro-ring gyro-d" />
      </span>

      {/* High-precision vector reticle bezel */}
      <svg className="sphere-svg" viewBox="-18 -18 436 436" aria-hidden="true">
        <defs>
          <radialGradient id="starkCoreVolumetric" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="var(--orb-hot)" stopOpacity="0.98" />
            <stop offset="18%" stopColor="var(--orb-primary)" stopOpacity="0.72" />
            <stop offset="48%" stopColor="var(--orb-primary)" stopOpacity="0.18" />
            <stop offset="78%" stopColor="var(--orb-secondary)" stopOpacity="0.06" />
            <stop offset="100%" stopColor="transparent" stopOpacity="0" />
          </radialGradient>
          <pattern id="starkHexMesh" width="18" height="15.588" patternUnits="userSpaceOnUse">
            <path
              d="M9 0 L18 4.5 L18 11.1 L9 15.6 L0 11.1 L0 4.5 Z"
              fill="none"
              stroke="var(--orb-primary)"
              strokeOpacity="0.16"
              strokeWidth="0.65"
            />
          </pattern>
          <clipPath id="starkCoreClip">
            <circle cx="200" cy="200" r="82" />
          </clipPath>
        </defs>

        {/* Outer calibrated compass ring */}
        <circle className="reticle-hairline" cx="200" cy="200" r="192" />
        <circle className="reticle-dash-outer" cx="200" cy="200" r="184" />

        <g className="compass-ring">
          {COMPASS_TICKS.map((t) => (
            <line
              key={t.key}
              x1="200"
              y1={t.major ? '16' : t.mid ? '21' : '25'}
              x2="200"
              y2={t.major ? '32' : '30'}
              className={t.major ? 'tick-major' : t.mid ? 'tick-mid' : 'tick-minor'}
              transform={`rotate(${t.angle} 200 200)`}
            />
          ))}
        </g>

        {/* Degree callouts floating outside bezel */}
        <g className="compass-numerals">
          <text x="200" y="-4">000°</text>
          <text x="411" y="203">090°</text>
          <text x="200" y="410">180°</text>
          <text x="-11" y="203">270°</text>
        </g>

        {/* Heavy segmented Stark armor arc plates */}
        <g className="stark-arc-slow">
          <path d="M 200 44 A 156 156 0 0 1 334 122" className="arc-thick-gold" />
          <path d="M 352 246 A 156 156 0 0 1 258 345" className="arc-thick-gold" />
          <path d="M 142 345 A 156 156 0 0 1 48 246" className="arc-thick-gold" />
          <path d="M 66 122 A 156 156 0 0 1 172 46" className="arc-thick-gold" />
        </g>

        {/* Counter-rotating secondary ice-teal telemetry segments */}
        <g className="stark-arc-rev">
          <path d="M 200 66 A 134 134 0 0 1 312 128" className="arc-thin-ice" />
          <path d="M 200 334 A 134 134 0 0 1 88 272" className="arc-thin-ice" />
          <circle cx="200" cy="66" r="2.8" className="node-ice" />
          <circle cx="200" cy="334" r="2.8" className="node-ice" />
        </g>

        {/* Precision inner aperture blades */}
        <g className="stark-aperture">
          <path d="M 200 94 A 106 106 0 0 1 292 147" className="arc-blade" />
          <path d="M 292 253 A 106 106 0 0 1 200 306" className="arc-blade" />
          <path d="M 108 253 A 106 106 0 0 1 108 147" className="arc-blade" />
          <line x1="200" y1="86" x2="200" y2="108" className="cross-tick" />
          <line x1="200" y1="292" x2="200" y2="314" className="cross-tick" />
          <line x1="86" y1="200" x2="108" y2="200" className="cross-tick" />
          <line x1="292" y1="200" x2="314" y2="200" className="cross-tick" />
        </g>

        {/* Geodesic hex neural core */}
        <circle cx="200" cy="200" r="82" fill="url(#starkCoreVolumetric)" className="core-volume" />
        <rect x="118" y="118" width="164" height="164" fill="url(#starkHexMesh)" clipPath="url(#starkCoreClip)" className="core-hex" />
        <circle cx="200" cy="200" r="82" className="reticle-core-edge" />
        <polygon points="200,148 245,174 245,226 200,252 155,226 155,174" className="core-hexagon" />
        <polygon points="200,164 231,182 231,218 200,236 169,218 169,182" className="core-hexagon-inner" />
        <circle cx="200" cy="200" r="24" className="core-pupil-ring" />
        <circle cx="200" cy="200" r="38" className="core-text-scrim" />
      </svg>

      {/* Center readout */}
      <div className="sphere-readout" aria-hidden="true">
        <span className="sphere-eq">
          {EQ_BARS.map((h, i) => (
            <i key={i} style={{ transform: `scaleY(${h})`, animationDelay: `${i * 75}ms` }} />
          ))}
        </span>
        <span className="sphere-title">M.A.R.S</span>
        <span className="sphere-state">{caption ?? STATE_CODE[state]}</span>
      </div>
    </button>
  )
}

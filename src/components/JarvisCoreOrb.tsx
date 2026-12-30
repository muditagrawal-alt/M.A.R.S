import type { ButtonHTMLAttributes } from 'react'

export type CoreOrbState = 'idle' | 'armed' | 'listening' | 'thinking' | 'speaking' | 'stopped'

const STATE_LABEL: Record<CoreOrbState, string> = {
  idle: 'STANDBY',
  armed: 'WAKE ARMED · "MARS"',
  listening: 'CAPTURING VOICE',
  thinking: 'PROCESSING',
  speaking: 'VOCALIZING',
  stopped: 'LOCKOUT',
}

export function JarvisCoreOrb({
  state,
  size = 220,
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
  const ticks = Array.from({ length: 36 }, (_, idx) => {
    const angle = (idx * 360) / 36
    const major = idx % 3 === 0
    return { angle, major, key: idx }
  })

  return (
    <button
      type="button"
      className={`jarvis-orb state-${state}${paused ? ' motion-paused' : ''}`}
      style={{ width: size, height: size }}
      onClick={onClick}
      aria-label={ariaLabel ?? `M.A.R.S core: ${STATE_LABEL[state]}`}
      {...rest}
    >
      <svg className="jarvis-orb-svg" viewBox="0 0 240 240" aria-hidden="true">
        <defs>
          <radialGradient id="marsCoreGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="var(--orb-core-hot)" stopOpacity="1" />
            <stop offset="42%" stopColor="var(--orb-primary)" stopOpacity="0.65" />
            <stop offset="100%" stopColor="var(--orb-primary)" stopOpacity="0" />
          </radialGradient>
        </defs>

        <circle className="orb-bg-ring" cx="120" cy="120" r="110" />
        <g className="orb-ring-outer">
          <path d="M 120 18 A 102 102 0 0 1 206 66" />
          <path d="M 218 148 A 102 102 0 0 1 154 216" />
          <path d="M 86 216 A 102 102 0 0 1 22 148" />
          <path d="M 34 66 A 102 102 0 0 1 102 20" />
        </g>

        <g className="orb-ticks">
          {ticks.map((t) => (
            <line
              key={t.key}
              x1="120"
              y1={t.major ? '28' : '32'}
              x2="120"
              y2={t.major ? '40' : '38'}
              className={t.major ? 'tick-major' : 'tick-minor'}
              transform={`rotate(${t.angle} 120 120)`}
            />
          ))}
        </g>

        <g className="orb-ring-mid">
          <path d="M 120 48 A 72 72 0 0 1 186 92" />
          <path d="M 120 192 A 72 72 0 0 1 54 148" />
        </g>

        <circle className="orb-ring-inner" cx="120" cy="120" r="54" />
        <circle className="orb-halo" cx="120" cy="120" r="46" fill="url(#marsCoreGlow)" />
        <circle className="orb-core-dot" cx="120" cy="120" r="16" />
      </svg>
      <div className="jarvis-orb-readout" aria-hidden="true">
        <span className="orb-label">M.A.R.S</span>
        <small>{caption ?? STATE_LABEL[state]}</small>
      </div>
    </button>
  )
}

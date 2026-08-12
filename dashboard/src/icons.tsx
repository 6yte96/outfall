interface P {
  size?: number
  strokeWidth?: number
  className?: string
}

const S = (p: P) => ({
  width: p.size ?? 18,
  height: p.size ?? 18,
  viewBox: "0 0 24 24",
  fill: "none" as const,
  stroke: "currentColor",
  strokeWidth: p.strokeWidth ?? 1.75,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  className: p.className,
})

export const IconPulse = (p: P) => (
  <svg {...S(p)}>
    <path d="M3 12h4l2.5-6 5 12 2.5-6h4" />
  </svg>
)

export const IconSignal = (p: P) => (
  <svg {...S(p)}>
    <path d="M4 14v-4M9 18V6M14 16V8M19 12v0" />
  </svg>
)

export const IconTable = (p: P) => (
  <svg {...S(p)}>
    <rect x="4" y="5" width="16" height="14" rx="2" />
    <path d="M4 10h16M9 10v9" />
  </svg>
)

export const IconSliders = (p: P) => (
  <svg {...S(p)}>
    <path d="M4 8h10M18 8h2M4 16h4M12 16h8" />
    <circle cx="16" cy="8" r="2" />
    <circle cx="10" cy="16" r="2" />
  </svg>
)

export const IconBook = (p: P) => (
  <svg {...S(p)}>
    <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
    <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
  </svg>
)

export const IconClose = (p: P) => (
  <svg {...S(p)}>
    <path d="M18 6L6 18M6 6l12 12" />
  </svg>
)

export const IconX = IconClose

export const IconCpu = (p: P) => (
  <svg {...S(p)}>
    <rect x="6" y="6" width="12" height="12" rx="2" />
    <path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" />
  </svg>
)

export const IconGlobe = (p: P) => (
  <svg {...S(p)}>
    <circle cx="12" cy="12" r="9" />
    <path d="M3.6 9h16.8M3.6 15h16.8M11.5 3a17 17 0 0 0 0 18M12.5 3a17 17 0 0 1 0 18" />
  </svg>
)

export const IconShield = (p: P) => (
  <svg {...S(p)}>
    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
  </svg>
)

export const IconCoin = (p: P) => (
  <svg {...S(p)}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 6v12M15 9.5a2.5 2.5 0 0 0-3-2.5c-2 0-3 1.5-3 3s1 2.5 3 3c2 0 3 1.5 3 3a2.5 2.5 0 0 1-3 2.5" />
  </svg>
)

export const IconGauge = (p: P) => (
  <svg {...S(p)}>
    <path d="M12 14l3-3" />
    <path d="M3.34 19a10 10 0 1 1 17.32 0" />
  </svg>
)

export const IconArrow = (p: P) => (
  <svg {...S(p)}>
    <path d="M5 12h14M12 5l7 7-7 7" />
  </svg>
)

export const IconBolt = (p: P) => (
  <svg {...S(p)}>
    <path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z" />
  </svg>
)

export const IconCode = (p: P) => (
  <svg {...S(p)}>
    <path d="M16 18l6-6-6-6M8 6l-6 6 6 6" />
  </svg>
)

export const IconSun = (p: P) => (
  <svg {...S(p)}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
  </svg>
)

export const IconMoon = (p: P) => (
  <svg {...S(p)}>
    <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z" />
  </svg>
)

export const IconWrench = (p: P) => (
  <svg {...S(p)}>
    <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" />
  </svg>
)

export const IconPlus = (p: P) => (
  <svg {...S(p)}>
    <path d="M12 5v14M5 12h14" />
  </svg>
)

export const IconTrash = (p: P) => (
  <svg {...S(p)}>
    <path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M10 11v6M14 11v6" />
  </svg>
)

export const IconAlertTriangle = (p: P) => (
  <svg {...S(p)}>
    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0zM12 9v4M12 17h.01" />
  </svg>
)

export const IconCheck = (p: P) => (
  <svg {...S(p)}>
    <polyline points="20 6 9 17 4 12" />
  </svg>
)
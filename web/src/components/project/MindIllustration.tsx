const symbols = {
  world: <>
    <path d="m4 31 20-10 20 10-20 11z" fill="currentColor" fillOpacity=".16"/>
    <path d="m4 25 20-10 20 10-20 10z" fill="var(--raised)"/>
    <path d="M24 26v-9M13 25v-5m22 5V14" strokeDasharray="2 3"/>
    <path d="m15 15 7-4m5-1 5 1" />
    <circle cx="13" cy="17" r="3.5" fill="var(--raised)"/>
    <circle cx="24" cy="9" r="4" fill="currentColor"/>
    <circle cx="35" cy="12" r="3" fill="var(--raised)"/>
    <path d="m19 25 5-2.5 5 2.5-5 2.5z" fill="currentColor"/>
  </>,
  machine: <>
    <path d="M8 18a17 17 0 1 1 .5 13" fill="currentColor" fillOpacity=".12"/>
    <path d="M7 10v9h9M24 12v12l7 4" strokeWidth="2.4"/>
    <circle cx="24" cy="24" r="2.2" fill="var(--raised)"/>
    <path d="M5 26h9l7-9m-7 9 7 8h7"/>
    <circle cx="5" cy="26" r="2.4" fill="currentColor"/>
    <circle cx="29" cy="34" r="2.4" fill="var(--raised)"/>
  </>,
  parallel: <>
    <rect x="4" y="8" width="28" height="24" rx="4" fill="currentColor" fillOpacity=".14"/>
    <path d="M4 15h28M9 11.5h.5m4 0h.5"/>
    <rect x="15" y="16" width="29" height="24" rx="4" fill="var(--raised)"/>
    <path d="M15 23h29m-24-3.5h.5m4 0h.5"/>
    <path d="m27 27 7 4.5-7 4.5z" fill="currentColor"/>
  </>,
  regression: <>
    <path d="m24 4 16 7v11q0 13-16 21Q8 35 8 22V11z" fill="currentColor" fillOpacity=".13"/>
    <path d="M19 21v-3a5 5 0 0 1 10 0v3" strokeWidth="2.3"/>
    <rect x="15.5" y="21" width="17" height="12" rx="3" fill="var(--raised)"/>
    <path d="m20.5 26.5 2.5 2.6 5-5" strokeWidth="2.2"/>
  </>,
}

export default function MindIllustration({ tool }: { tool: keyof typeof symbols }) {
  return <svg className="mind-illustration" aria-hidden="true" viewBox="0 0 48 48" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    {symbols[tool]}
  </svg>
}

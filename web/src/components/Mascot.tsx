/** 若境 mascot: a lime handheld console with a pixel face (sibling of 若灵's lime buddy). */
export default function Mascot() {
  return (
    <svg className="mascot" viewBox="0 0 160 150" aria-hidden="true">
      <defs>
        <linearGradient id="rj-body" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#e9f9b8" />
          <stop offset=".55" stopColor="#c6ea6a" />
          <stop offset="1" stopColor="#93c43c" />
        </linearGradient>
        <linearGradient id="rj-screen" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fbfff0" />
          <stop offset="1" stopColor="#eef8d3" />
        </linearGradient>
        <radialGradient id="rj-glow" cx=".5" cy=".5" r=".5">
          <stop offset="0" stopColor="#d7f28a" stopOpacity=".55" />
          <stop offset="1" stopColor="#d7f28a" stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="82" cy="78" r="70" fill="url(#rj-glow)" />
      <ellipse cx="80" cy="140" rx="40" ry="6" fill="#1a1f12" opacity=".1" />
      <path d="M80 28V15" stroke="#7aa832" strokeWidth="4" strokeLinecap="round" />
      <path d="M80 3l3.2 6.6 7 1-5.1 4.9 1.2 7L80 19.2l-6.3 3.3 1.2-7-5.1-4.9 7-1z" fill="#ffb84d" />
      <rect x="34" y="28" width="92" height="108" rx="24" fill="url(#rj-body)" />
      <rect x="34" y="28" width="92" height="108" rx="24" fill="none" stroke="#7fae35" strokeOpacity=".35" strokeWidth="2" />
      <rect x="45" y="40" width="70" height="50" rx="13" fill="url(#rj-screen)" />
      <rect x="59" y="54" width="9" height="12" rx="2.5" fill="#1c2114" />
      <rect x="92" y="54" width="9" height="12" rx="2.5" fill="#1c2114" />
      <rect x="62" y="56" width="3" height="3" rx="1" fill="#fff" />
      <rect x="95" y="56" width="3" height="3" rx="1" fill="#fff" />
      <ellipse cx="54" cy="74" rx="6" ry="3.5" fill="#ff9e9e" opacity=".55" />
      <ellipse cx="106" cy="74" rx="6" ry="3.5" fill="#ff9e9e" opacity=".55" />
      <path d="M74 72q6 5 12 0" stroke="#1c2114" strokeWidth="3" fill="none" strokeLinecap="round" />
      <rect x="51" y="108" width="22" height="7" rx="2.5" fill="#2a3318" opacity=".85" />
      <rect x="58.5" y="100.5" width="7" height="22" rx="2.5" fill="#2a3318" opacity=".85" />
      <circle cx="100" cy="106" r="5.5" fill="#ffb84d" />
      <circle cx="111" cy="116" r="5.5" fill="#2a3318" opacity=".85" />
      <path d="M46 38q7-7 18-8" stroke="#fff" strokeOpacity=".7" strokeWidth="4" fill="none" strokeLinecap="round" />
    </svg>
  )
}

const landscapes = [
  <g fill="currentColor">
    <path d="M0 118 42 106 81 108 119 101 164 110 205 115 170 119 90 123 0 128Z" />
    <path d="M103 106 107 70H117L121 106ZM104 68H120V71H104ZM105 59 112 53 119 59V61H105Z" />
    <path fill="#ffefb8" d="M107 61H117V68H107ZM109 81H112V86H109Z" />
    <path fill="#fff8cb" opacity=".46" d="M117 63 206 47 206 71 117 66Z" />
    <path d="M132 107V95L141 88 151 95V107Z" />
    <path fill="#ffefb8" d="M136 96H139V101H136ZM144 96H147V101H144Z" />
  </g>,
  <g fill="currentColor">
    <path d="M0 75 37 89H60V72H69V86H76V55H92V99H103V77H109V65H119V84H124V46H129V32H131V46H137V88H142V73H155V94H163V68H172V84H180V97H188V86H194V97H217V106H0Z" />
    <path stroke="#ffedbd" strokeWidth="2" strokeDasharray="3 5" d="M81 61V83M87 70V96M130 52V79M113 72V96M148 77V92M168 72V98" />
    <path opacity=".6" d="M0 104H190L172 110H119L133 115H47L0 123Z" />
  </g>,
  <g fill="currentColor">
    <path d="M0 91 57 82 73 87 106 82 137 89 171 104 198 110 146 114 62 111 0 117Z" />
    {[44, 61, 80, 96, 108, 140, 154].map((position, index) => <path key={position}
      transform={`translate(${position} ${index > 4 ? 98 : 89}) scale(${[1, .6, .8, .5, 1.2, .7, .45][index]})`}
      d="M-1 0V-6H-12L-5-16H-9L-3-25H-6L0-38 6-25H3L9-16H5L12-6H1V0Z" />)}
    <path d="M212 119H244L239 123H216ZM226 116V94L213 116ZM228 116V98L237 116Z" />
  </g>,
]

export default function ProjectCover({ id }: { id: string }) {
  let seed = 0
  for (const char of id) seed = (seed * 31 + char.charCodeAt(0)) >>> 0
  const scene = (seed >>> 8) % landscapes.length
  return <div className={`project-card-cover cover-${seed % 6}`} aria-hidden="true">
    <svg viewBox="0 0 400 140" preserveAspectRatio="xMidYMid slice" focusable="false">
      <g transform={seed & 64 ? 'translate(400) scale(-1 1)' : undefined}>
        <g fill="#fff7df">
          <path d="m158 26 1.5 4 4 1.5-4 1.5-1.5 4-1.5-4-4-1.5 4-1.5ZM318 41l1 3 3 1-3 1-1 3-1-3-3-1 3-1ZM61 39l1 3 3 1-3 1-1 3-1-3-3-1 3-1Z" />
          <path stroke="#fff7df" strokeWidth="2" strokeLinecap="round" strokeDasharray=".1 29" d="M21 19 253 54M90 47 290 10M284 38 387 21" />
          <path opacity=".75" d="M176 45 224 18 178 47Z" />
          <circle cx="266" cy="64" r="41" opacity=".14" />
          <circle cx="266" cy="64" r="31" opacity=".24" />
          <circle cx="266" cy="64" r="24" />
          {scene === 1 && <ellipse cx="266" cy="64" rx="44" ry="6" fill="none" stroke="#fff7df" strokeWidth="2" transform="rotate(-23 266 64)" />}
        </g>
        <path fill="currentColor" opacity=".24" d="M0 44 43 63 75 58 106 77 148 60 173 70 206 59 247 83 285 66 306 71 365 48 400 61V105H0Z" />
        <path fill="currentColor" opacity=".42" d="M0 55 60 81 105 90 128 77 178 93 232 80 245 86 288 76 309 84 376 56 400 54V106H0Z" />
        <path fill="#fff3dc" opacity=".57" d="M0 103H400V140H0Z" />
        <path fill="currentColor" opacity=".46" d="M258 105 308 92 353 76 380 78 400 73V115L326 110Z" />
        <path stroke="white" opacity=".86" strokeWidth="1.6" strokeLinecap="round" d="M245 106H286M210 110H240M253 111H279M267 115H300M236 119H270M259 124H277M197 130H250" />
        {landscapes[scene]}
        <path fill="currentColor" d="M0 108 29 116 43 114 69 123 98 126 152 140H0ZM252 140 309 122 334 119 362 105 389 102 400 97V140Z" />
      </g>
    </svg>
  </div>
}

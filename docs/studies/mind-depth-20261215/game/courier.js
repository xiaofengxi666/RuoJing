// Draw the pilot in front of the suspension lines and behind the wicker rail.
export const letter = '<svg viewBox="0 0 52 38"><use href="#mail"/></svg>';
export const courier = `<svg viewBox="0 0 200 314" xmlns="http://www.w3.org/2000/svg" stroke="#412d40" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">
<defs>
  <linearGradient id="red" x2=".25" y2="1"><stop stop-color="#ff9772"/><stop offset=".34" stop-color="#ff5c48"/><stop offset=".8" stop-color="#e6343c"/><stop offset="1" stop-color="#a92740"/></linearGradient>
  <linearGradient id="silk" x2="0" y2="1"><stop stop-color="#fff9d9"/><stop offset=".63" stop-color="#fff1b2"/><stop offset="1" stop-color="#ed9844"/></linearGradient>
  <linearGradient id="bronze" x2="0" y2="1"><stop stop-color="#ffe787"/><stop offset=".56" stop-color="#ffbd4c"/><stop offset="1" stop-color="#d66d2d"/></linearGradient>
  <linearGradient id="blue" x2="0" y2="1"><stop stop-color="#518cbf"/><stop offset="1" stop-color="#1a416c"/></linearGradient>
  <g id="mail" stroke="#403349" stroke-width="2.5" stroke-linejoin="round">
    <rect x="1.5" y="2" width="49" height="34" rx="4" fill="#ffdf95"/>
    <path d="M3 33l20-17h6l20 17" fill="#fff2c3" stroke="#c38145" stroke-width="1.4"/>
    <path d="M2 6q0-4 4-4h40q4 0 4 4L29 22q-3 2-6 0Z" fill="#fffdeb"/>
    <circle cx="26" cy="21" r="5.1" fill="#f24b41" stroke="#a73a35" stroke-width="1.6"/>
    <path d="M23.5 20l2-2" stroke="#ffbc83" stroke-width="1.4"/>
  </g>
</defs>
<path d="M28 126l45 143m100-143-45 143M61 149l16 85m62-85-16 85" fill="none" stroke="#75463d" stroke-width="2.7"/>
<path d="M90 8V5q10-4 20 0v4" fill="url(#bronze)"/>
<path d="M100 7C42 7 4 45 4 91q-1 43 67 88l9 11h40l9-11q69-45 67-88C196 45 158 7 100 7Z" fill="url(#red)" stroke-width="3.8"/>
<g stroke="#b44838" stroke-width="1.9" fill="url(#silk)">
  <path d="M98 7C29 15 5 96 63 155l26 29 6-1C64 132 50 26 98 7Z"/>
  <path d="M102 7c69 8 93 89 35 148l-26 29-6-1c31-51 45-157-3-176Z"/>
</g>
<path d="M13 120Q97 147 187 120q-20 35-65 65H78q-44-30-65-65" fill="#b62e421e" stroke="none"/>
<path d="M9 119q10 18 29 11 15 25 37 10 25 25 50 0 22 15 37-10 19 7 29-11" stroke="#7a3d35" stroke-width="2.4" fill="none"/>
<g fill="#ffc94d" stroke="#763138" stroke-width="2">
  <circle cx="38" cy="130" r="4.6"/><circle cx="75" cy="140" r="4.6"/><circle cx="125" cy="140" r="4.6"/><circle cx="162" cy="130" r="4.6"/>
  <path d="M32 132l6 16 7-13m24 8 12 14 1-15m36 0 1 15 12-14m24-8 7 13 6-16"/>
</g>
<path d="M22 65q5-17 20-28m10-7 6-3m23 17q2-11 9-19" fill="none" stroke="#fffadb" opacity=".56" stroke-width="6"/>
<path d="M186 69q9 55-69 106l-42 1-35-23 38 33h44q72-46 73-89" fill="#9516373d" stroke="none"/>
<g class="wing" fill="#fff2b6">
  <path d="M78 81q-18 1-38-7 1 11 12 15l-5 1q6 10 15 10-1 7 16 8m44-27q18 1 38-7-1 11-12 15l5 1q-6 10-15 10 1 7-16 8"/>
  <path d="M54 88l16 4m60 0 16-4" stroke="#db943c" stroke-width="2"/>
  <use href="#mail" transform="translate(70 69) scale(1.16)"/>
</g>
<path d="M74 178q26 5 52 0l-4 12q-20 5-44 0Z" fill="#813b2e"/>
<rect x="73" y="176" width="54" height="9" rx="4" fill="url(#bronze)"/>
<g class="tail">
  <path d="M81 244Q57 231 38 241T4 234q2 13 10 17l-8 6q16 7 34-1t34 1" fill="#058888"/>
  <path d="M18 250q12 1 21-4t19-3" fill="none" stroke="#32d7b1"/>
  <path d="M77 254Q60 245 39 271l11-1 3 7 24-15" fill="#16ba9c"/>
</g>
<path d="M79 269q-17-28 21-29t20 29" fill="#286a8d"/>
<path d="M70 244q30 8 60 0l-2 10q-30 9-56 0Z" fill="#25c9aa"/>
<path d="M66 218l-1-22q1-6 7-2l17 10h23l16-10q6-4 6 2l-1 22q13 31-33 32-47 0-34-32Z" fill="#ffb347" stroke-width="3.6"/>
<path d="M70 199l11 8-10 6m58-14-11 8 10 6" fill="#f5826a" stroke="#d8763e" stroke-width="1.7"/>
<path d="M67 231q15 3 23-4l10-8 10 8q10 7 23 4-3 16-33 17t-33-17" fill="#fff0c9" stroke="none"/>
<path d="M66 219l9 4m58-4-8 4" stroke="#ce6b32" stroke-width="3.8"/>
<g class="blink" fill="#302439" stroke="none">
  <ellipse cx="85" cy="229" rx="3.6" ry="5"/><ellipse cx="116" cy="229" rx="3.6" ry="5"/>
  <circle cx="86" cy="227" r="1.25" fill="white"/><circle cx="117" cy="227" r="1.25" fill="white"/>
</g>
<path d="M98 234h5l-2.5 2Z" stroke-width="1.8"/>
<path d="M94 237q2 4 6.5 0 4 4 6.5 0" fill="none" stroke-width="1.9"/>
<path d="M74 235h5m43 0h5" stroke="#fd8e74" stroke-width="4"/>
<path d="M71 231l-10-3m11 8-10 2m66-7 11-3m-12 8 11 2" stroke-width="1.7"/>
<g transform="rotate(7 100 209)">
  <path d="M79 210q-12-13 3-17 19-8 37 0 12 5 2 17Z" fill="url(#blue)"/>
  <path d="M79 204h42v8H79Z" fill="#ffbe46" stroke-width="2.3"/>
  <path d="M78 210h48q6 7-20 7t-28-7" fill="#163355" stroke-width="2.4"/>
  <circle cx="100" cy="201" r="7.5" fill="#ffbc3a" stroke-width="2.1"/>
  <path d="M100 196l1.4 3.7 4 1-4 1.5-1.4 3.6-1.4-3.6-4-1.5 4-1Z" stroke="none" fill="white"/>
</g>
<path d="M62 263h76l-8 39q-30 9-60 0Z" fill="#ac5933" stroke-width="3.8"/>
<path d="M67 266h56l-5 36-45-2Z" fill="#e39444" stroke="none"/>
<path d="M76 266l6 35m42-35-6 35M68 278h64M70 292h60" stroke="#87492d" fill="none" stroke-width="2"/>
<rect x="58" y="257" width="84" height="12" rx="6" fill="url(#bronze)"/>
<path d="M71 260c-2-14 18-14 17-1q-2 8-9 4-6 3-8-3Zm41-1c-1-13 19-13 17 1q-2 6-8 3-7 4-9-4Z" fill="#fff0c9" stroke-width="2.8"/>
<use href="#mail" transform="translate(85 274) scale(.59)"/>
</svg>`;

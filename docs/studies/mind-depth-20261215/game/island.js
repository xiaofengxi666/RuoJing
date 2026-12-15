// One illustration per stop. The exact same element travels from preview to destination.
const palette = [
  ["#fa6841","#c63635","#ffb331"],["#26bcb5","#176199","#80f0c1"],
  ["#ad82e8","#6551a3","#f2bdf4"],["#ffb329","#df5824","#ffed92"],["#fa6385","#af2b63","#ffbaa5"]
];
function pine(x,y,s) {
  return `<g transform="translate(${x} ${y}) scale(${s})" stroke="#23465a">
    <path d="M-3 1l1-23h5L4 1Z" fill="#7d5238"/>
    <path d="M0-82l15 31-6-1 13 23-7-1 13 21-23-4-5 5-6-5-22 4 14-23-7 2 14-24-7 3Z" fill="#168477"/>
    <path d="M0-79l3 24-5 1 5 18-5-2 3 21-8-4-13 6 13-22-7 2 12-24-6 3Z" stroke="none" fill="#83ce56"/>
    <path d="M0-48l9 9m-10 8-7 8" fill="none" stroke="#156a62" stroke-width="2"/>
  </g>`;
}
function landmark(i,roof,dark) {
  const shapes = [
    `<path d="M183 138V78h19v60" fill="#bc683d"/><path d="M179 79V68h27v11Z" fill="#fbba73"/><path d="M191 62q-7-10 5-15t2-15" stroke="#fff9e8" stroke-width="8" opacity=".86" fill="none"/>`,
    `<path d="M170 145l8-92h26l9 92Z" fill="#fff7c6"/><path d="M177 71h28l2 16h-32ZM173 105h36l2 16h-39Z" fill="#f4553e" stroke="none"/>
    <path d="M170 53h42v8h-42Zm6-6V29h30v18Z" fill="#ffd862"/><path d="M169 30l22-19 22 19Zm-2 17h48v7h-48Z" fill="${roof}"/>
    <path d="M188 30v16m-19 1v-9m44 9v-9m-27 33h8v10h-8Z" fill="#396c85"/>`,
    `<path d="M169 138l11-78h20l10 78Z" fill="#f7d195"/><path d="M165 72l24-39 24 39Z" fill="${roof}"/>
    <g transform="translate(190 59) rotate(-32)" fill="#fff7cf">${[0,90,180,270].map(a=>`<path transform="rotate(${a})" d="M0 0v-47h13l-4 31H0"/>`).join("")}<circle r="7" fill="#ffae41"/></g>`,
    `<path d="M159 131V65h60v66Z" fill="#ffd68b"/><path d="M160 66q0-30 28-30t30 30Z" fill="${dark}"/>
    <path d="M175 61q0-23 15-22" stroke="${roof}" stroke-width="6" fill="none"/><path d="M154 65h69v8h-69Z" fill="#fff4ad"/>
    <path d="M186 38l17-25 15 10-19 22Z" fill="#3888a5"/><path d="M204 10l18 11-5 8-18-11Z" fill="#ffe081"/>`,
    `<path d="M185 148l5-78m0 36 24-25m-24 7-24-16" fill="none" stroke="#754235" stroke-width="9"/>
    <path d="M161 86q-34-4-22-32-2-24 26-21 18-28 37-7 34-1 26 29 18 25-12 34-11 18-37 0Z" fill="#ff8393"/>
    <path d="M149 58q-4-19 20-18 13-26 33-6 17-2 16 14-13-6-18 6-20-8-29 4-13-8-22 0" fill="#ffc4bb" stroke="none"/>`
  ];
  return shapes[i];
}

export function island(i) {
  const [roof,dark,light] = palette[i];
  const bloom = (x,y,n) => `<g transform="translate(${x} ${y})" stroke="none">
    <path d="M-5 3l2 6 2-7 5 5" stroke="#2b8754" fill="none" stroke-width="2"/>
    <circle cy="2" r="3" fill="${n%2?"#fffbe7":"#ff7162"}"/><circle cx="5" cy="-2" r="2.2" fill="#fff18c"/>
  </g>`;
  return `<svg class="land" viewBox="0 0 260 258" stroke="#2e3b4c" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
  <path fill="#794441" d="M17 168l18 31 20 1 13 21 25 1 13 24 21 5 22-11 12-21 26 1 14-15 19-4 22-37Z"/>
  <path fill="#bc6740" stroke="none" d="M24 169l13 26 19 1 11 15-3-30 20 8 11 30 25 26 4-57 18-2-11 59 18-17 6-34 24-7-12 27 18-6 5-16 28 5 21-34Z"/>
  <path fill="#ffaf59" stroke="none" d="M30 175l15 9 6 12-13-3Zm32 5 15 4 8 29-12 3Zm40 8 16 5 1 42-8-8Zm64-6 12-2-14 27Z"/>
  <path d="M56 198l-4-21m40 44-6-25m40 52 4-32 8-22m20 29 8-33m34 13 8-22" fill="none" stroke="#523844" stroke-width="2.5"/>
  <path d="M8 154q-3 18 20 21 12 13 30 8 12 13 30 7 19 12 36 2 26 12 42-2 22 7 32-6 22 6 32-10 26 0 21-21Z" fill="#24845d"/>
  <path d="M9 156q-2-19 56-27 63-14 135 1 57 10 51 29-2 9-25 9-10 11-29 8-9 9-28 5-11 7-29 5l-15-4q-21 8-40-2-22 3-30-6-17 3-27-8-13 1-19-10Z" fill="#8ace49"/>
  <path d="M14 155q5-23 99-22 114-5 134 23-46 16-105 12-22 15-70 0-33 1-58-13Z" fill="#c6eb61" stroke="none"/>
  <ellipse cx="125" cy="149" rx="91" ry="12" stroke="none" fill="#5eae45"/>
  ${pine(43,149,.91)}${pine(65,142,i===2?.72:1.24)}${pine(227,146,.94)}
  ${landmark(i,roof,dark)}
  <path d="M67 143V98l47-41 41 38v49Z" fill="#fff4ce"/>
  <path d="M155 96l42 1v43l-42 5Z" fill="#e29b59"/>
  <path d="M70 110l44-38 39 38v-12l-40-40-43 42Z" fill="#ffc97c" stroke="none"/>
  <path d="M107 49V9" fill="none"/><path d="M108 10q12-5 22 0t16 0l-5 9 5 9q-10 2-20-2t-18 0Z" fill="#ff5340"/>
  <path d="M112 16h11v4h-11" stroke="none" fill="#fff0b1"/>
  <circle cx="107" cy="7" r="3.5" fill="#ffcc45" stroke-width="2"/>
  <path d="M108 47l54 3 44 52-48 4Z" fill="${dark}"/>
  <path d="M118 50l42 3 36 42-36 3Z" fill="${roof}" stroke="none"/>
  <path d="M125 63l46 1m-33 13h43m-31 15 44-1m-63-38 7 9m22 4 9 11m-8 0 12 15" fill="none" stroke="${dark}" stroke-width="2"/>
  <path d="M53 102l48-56q7-6 14 1l53 55-12 7-48-48-43 48Z" fill="${roof}"/>
  <path d="M63 97l44-49 49 49" stroke="${light}" fill="none" stroke-width="3.7"/>
  <circle cx="109" cy="88" r="12.4" fill="#ffbc48"/>
  <circle cx="109" cy="88" r="9.5" stroke="none" fill="#fff6d9"/>
  <path d="M109 81v7l5 3" stroke-width="2.3" fill="none"/>
  <path d="M94 145v-34h33v34Z" fill="${dark}"/>
  <path d="M99 144v-26h23v26Z" stroke="none" fill="${roof}"/>
  <circle cx="117" cy="132" r="2.8" fill="#ffd45c" stroke-width="1.2"/>
  <use href="#mail" transform="translate(94 105) scale(.625)"/>
  ${[74,133,168].map(x=>`<g transform="translate(${x} 114)" stroke-width="2.4"><rect width="14" height="20" fill="#80def2"/>
    <path d="M2 9l9-7h1v4l-9 8" fill="#fff9df" stroke="none"/><path d="M0 11h14m-16 9h18" fill="none"/></g>`).join("")}
  <path d="M71 145h85m-65 0h38l4 7H87Z" fill="#ffe398"/>
  <path d="M94 154h33q4 6 27 12t-2 19l-31-4-24 2q48-11 19-18t-22-11" stroke="none" fill="#ffd482"/>
  <path d="M162 157q-8-12 7-17 5-16 25-10 18-20 30 4 21-2 16 19Z" fill="#55b544" stroke="#2e7451"/>
  <path d="M174 142q3-11 21-5 11-18 23-2" fill="none" stroke="#abdf55" stroke-width="6"/>
  <path d="M48 161v-26h7v26Z" fill="#945035"/>
  <path d="M36 141v-17q1-14 12-14h15q11 0 11 15v16Z" fill="#d43935"/>
  <path d="M36 141v-17q10-26 20 0v17Z" fill="#ff5940"/>
  <path d="M40 127h12m11 4v-26h11v9h-9" fill="#ffbe34"/>
  ${[[25,153],[37,163],[68,156],[82,165],[89,173],[168,169],[189,158],[209,162],[225,154]].map(([x,y],k)=>bloom(x,y,k)).join("")}
  <g stroke="#235b48" fill="#4db76c" stroke-width="2">
    <path d="M49 177q-3 19 8 35m129-32q7 26-8 45m36-50q5 20-6 32" fill="none"/>
    ${[[50,189],[53,199],[187,195],[185,206],[181,218],[214,188],[211,200]].map(([x,y])=>`<path transform="translate(${x} ${y})" d="M0 0q-11-6-9 3l9 5 7-5q5-9-7-3Z"/>`).join("")}
  </g></svg>`;
}

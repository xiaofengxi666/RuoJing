// Cel portraits and the heads of the field puppets share the same hair designs.
// Each palette is ink, deepest shade, midtone, lit plane, edge light, iris, eye glow.
import { canvas, pen } from './paint.js'
import { CREW } from './rules.js'

const palette = [
  ['#381b2b', '#771f38', '#bf3546', '#ff6750', '#ffba7e', '#ba4323', '#ffdf59'],
  ['#26304d', '#536589', '#9aaed2', '#ebf3ff', '#ffffff', '#334cbb', '#2cf2ff'],
  ['#1d2533', '#4c4443', '#877666', '#d6b987', '#fff0cc', '#146776', '#58f4d5'],
  ['#183449', '#236276', '#3ba5ac', '#80edda', '#e2fff0', '#006f82', '#b8ff88'],
  ['#1d132d', '#362459', '#493583', '#8661bc', '#cc94ed', '#7f307c', '#ff819e'],
  ['#442439', '#923e28', '#de762d', '#ffb83e', '#fff398', '#6e4196', '#ff75df'],
]
const ink = '#151d2e', snow = '#fffbee', gold = '#ffbf42'
const hairBase = 'M-92 25 Q-128 -41 -81 -97 Q-48 -145 13 -133 C94 -138 137 -59 107 33 L94 8 Q93 65 64 102 L55 50 L-60 58 L-100 90Z'
const face = 'M-86 -12 C-85 -58 -43 -90 8 -85 C82 -79 104 -29 82 24 Q76 41 69 52 Q62 68 37 85 Q3 107 -14 111 Q-23 112 -33 105 L-68 78 Q-82 67 -84 47 L-87 33Z'
const smallFace = 'M-94 -13 C-94 -82 -54 -97 6 -90 Q112 -74 92 20 Q85 86 12 100 Q-37 113 -78 76 Q-98 56 -94 -13Z'

function eye(c, id, small, far) {
  const { p, oval, line, radial } = pen(c)
  const [dark, , , , , iris, shine] = palette[id]
  const sharp = [0, 2, 4].includes(id), lashes = '#271929'
  c.save()
  c.translate(far ? (small ? -57 : -55) : (small ? 32 : 26), small ? 34 : 21)
  c.scale(far ? (small ? -1.01 : -.82) : small ? 1.21 : 1, small ? 1.34 : id === 2 ? .72 : sharp ? .88 : 1)
  c.rotate(id === 2 ? -.23 : sharp ? -.11 : id === 3 ? .085 : .026)
  if (id === 2) c.scale(.98,.88)
  const shape = 'M-25 4 Q-20 -16 1 -17 Q20 -18 27 -11 C24 4 23 17 7 20 Q-15 23 -25 4Z'
  // Eye socket, cool lid shadow and faceted iris under the upper lash.
  p('M-26 4 Q-16 -27 17 -21 L29 -23 L25 -4Z', '#e7a99e8f')
  p(shape, line(0,-18,0,10,'#a98992','#fcf4ee','#fffcf8'))
  c.save()
  c.clip(new Path2D(shape))
  c.translate(far ? 4 : -3, 0)
  oval(0, .3, 15.8, 21, line(0,-13,0,19,ink,iris,shine), lashes, 1.9)
  oval(0, 1, 6.9, 13.7, line(0,-4,0,14,ink,dark,iris))
  p('M-13 6 Q-10 16 -6 16 L-5 12 Q0 18 7 10 L9 14 L14 7 Q7 25 -6 18Z',shine)
  for (let j = -5; j <= 5; j++) {
    c.save()
    c.rotate(j * .235)
    oval(0, 13.7, .48, 2.6, '#fffada8a')
    c.restore()
  }
  p('M-18 0 L-14 -14 L13 -18 L17 1 Q9 -5 0 1 Q-7 -5 -18 0Z', '#19132b9a')
  oval(-4, 11, 15, 12, radial(-4,11,12,shine + '97',shine + '00'))
  c.restore()
  p('M-26 5 Q-25 -12 -5 -18 Q4 -21 20 -17 Q28 -15 35 -23 L29 -14 L35 -15 L25 -4 L19 -2 L23 -9 Q14 -16 0 -14 Q-17 -13 -26 5Z', lashes, lashes, 1.5)
  p('M5 -17 Q18 -13 28 -24 Q27 -17 23 -15 L36 -20 Q27 -7 19 -8Z',lashes)
  p('M-24 0 Q-15 -16 -5 -15 Q5 -19 23 -11 Q12 -15 -1 -13 Q-15 -11 -24 0Z',dark)
  p('M-12 18 Q5 25 20 15 L23 12 L20 17 L22 19 L18 18 Q11 24 -12 18Z', '#803e4c')
  p('M-21 -13 Q-13 -23 2 -23 M25 2 L29 1',null,'#a36b66',1.4)
  const shift = far ? 9 : -9
  oval(shift,-8,4.1,5.4,'#fffef5',null,0,far?.7:-.7)
  oval(-shift*.94,5,2.3,2.4,'#fff')
  oval(shift*1.55,0,1.3,1.3,'#ffffed')
  oval(6,-17,3,.68,'#ffffff99')
  c.restore()
}

function features(c,id,small,blink) {
  const { p, oval, radial, line, star } = pen(c)
  const [dark,shade] = palette[id]
  const form = small ? smallFace : face
  const skin = id === 2 ? ['#d48e6e','#febf87','#ffdbac'] : ['#edaaa0','#ffdecd','#fff3da']
  p('M62 16 C82 -6 110 11 90 36 Q80 51 62 52Z',skin[1],dark,3)
  p('M75 21 Q87 8 89 21 Q86 15 75 33Z','#c0736a')
  p(form, line(-13,-60,0,109,skin[0],skin[1],skin[2],skin[1]),dark,small ? 4 : 2.2)
  c.save()
  c.clip(new Path2D(form))
  p('M-90 -26 Q-88 7 -80 33 L-76 4 L-38 0 L-46 8 L-15 -4 L-21 11 L9 -5 Q7 6 25 13 L21 1 L66 17 Q62 50 40 66 Q57 64 70 49 L71 81 L109 37 L95 -104 L-98 -99Z', '#b85f6960')
  for (const x of [-66,42]) {
    oval(x,small?61:50,27,24,radial(x,small?61:50,27,'#ff7a8085','#ff869400'))
    if (!small && id!==2) for (let j=0;j<4;j++) p('M'+(x+j*4-5)+' 46 l-3 6',null,'#ce6e6861',1)
  }
  c.restore()
  if(blink){
    p('M-82 33 Q-58 47 -35 33 M3 34 Q27 49 61 31',null,'#291b30',5.7)
    p('M-72 37 L-86 31 M49 37 L63 33',null,'#291b30',4)
  }else for(const far of [true,false]) eye(c,id,small,far)
  if (!small) {
    p('M-22 35 Q-21 48 -26 53 L-18 57 L-21 54Z','#bc686053')
    p('M-24 52 L-22 54',null,'#9b5c5b',1.4)
    oval(-20,50,1.5,2.9,'#fffdfa')
    p('M-28 75 Q-16 72 -6 74 Q-17 86 -28 75Z','#e674774e')
    p('M-24 81 L-15 81',null,'#fffbf1',1.3)
    p('M-75 -7 Q-60 -14 -32 -4 L-32 -7 Q-62 -20 -75 -7 M-1 -7 Q26 -21 51 -12 Q28 -17 1 -3Z',shade)
  }
  if (id===2) p('M-78 -5 L-37 -1 L-33 4 L-66 0Z M-1 2 L44 -12 L51 -9 L3 7Z',dark)
  const smile=[0,3,5].includes(id)
  p(small ? (smile?'M-22 71 Q-13 78 -3 69':'M-19 74 Q-14 71 -6 74') :
    (smile?'M-29 75 Q-16 78 -4 72 M-2 71 L0 70':'M-29 75 Q-18 72 -8 74 L-5 75'),
    null,small ? dark : '#833b41',small?3.6:1.75)
  if(id===4) oval(47,47,1.6,1.6,dark)
  if(id===5 && !small) p('M-26 75 Q-12 78 -4 72 Q-11 87 -20 83Z','#c76c60','#96434a',1)
  if(id===2) p('M36 37 L49 46 M33 42 L43 49',null,'#efad8e',2)
  oval(81,43,3,5,gold,dark,1.4)
  star(81,41,4,snow)
}

// Large shapes define the silhouette. Coloured half-tones and curved cuts pick out strands.
function fringe(c,id,small) {
  const { p, oval, line } = pen(c)
  const [dark,shade,mid,lit,edge] = palette[id]
  const fill = line(-42,-117,14,64,mid,lit,mid,shade)
  const top = line(-59,-135,47,46,lit,mid,shade)
  const cut = (d, color=fill) => p(d,color,dark,small?4.4:2)
  const stroke = (d,color=shade,w=1.45) => p(d,null,color,w)
  // Side locks fall forward of the ear.
  if (id===1 || id===4) {
    cut('M-82 -69 Q-129 -24 -103 53 Q-92 89 -122 135 Q-99 125 -89 85 Q-81 120 -91 139 C-62 101 -75 47 -79 6Z')
    cut('M30 -83 Q94 -63 77 47 C69 102 103 131 81 177 Q121 127 93 74 L114 91 C93 26 151 -15 80 -103Z')
    p('M73 -28 C95 37 63 84 95 124 Q83 99 90 43 Q102 -37 73 -28Z',lit)
    stroke('M99 -12 Q103 17 94 55',edge,2)
  } else {
    cut('M-77 -78 Q-133 -27 -98 45 L-114 38 Q-103 65 -79 76 Q-70 48 -83 12Z')
    cut('M51 -73 C119 -33 80 25 112 69 L95 63 L105 100 Q77 83 72 54 Q68 81 56 92 Q66 44 48 4Z')
    p('M81 -35 C78 16 107 39 93 60 Q71 37 81 -35Z',mid)
  }
  cut('M-101 24 C-120 -38 -100 -96 -48 -121 Q-14 -139 14 -131 C91 -136 129 -59 111 20 Q100 -12 90 -21 Q94 9 109 27 Q87 18 79 -3 L78 32 Q53 7 57 -27 L-1 -26 L-79 -2 L-90 -23 Q-98 -3 -101 24Z',top)
  if (id===0 || id===2 || id===5) {
    cut('M-15 -105 C-56 -103 -91 -79 -86 -29 L-101 -4 Q-85 -6 -72 -25 L-74 -8 Q-40 -15 -31 -48 Q-29 -11 -53 1 C-24 3 -7 -30 -5 -62Z')
    cut('M-7 -105 C-38 -80 -10 -46 -31 -4 L-13 -19 Q-14 -1 -28 13 Q7 5 11 -43 Q24 -5 54 -1 Q41 -15 39 -33 C57 -6 84 2 70 46 Q95 12 73 -34 L93 -4 Q77 -82 22 -102',fill)
    p('M-85 -32 Q-78 -72 -44 -86 Q-69 -62 -60 -39 Q-52 -58 -31 -59 L-61 -16 L-58 -28 L-72 -15 Q-66 -24 -64 -44 L-79 -32Z',lit)
    p('M-26 -74 Q-12 -55 -22 -28 L-7 -38 L-15 1 Q5 -14 4 -58 L13 -39 Q21 -25 31 -23 L21 -50 Q44 -30 53 -34 Q28 -61 -26 -74Z',lit)
    p('M9 -84 Q38 -74 56 -37 L47 -45 Q57 -17 70 -12 Q64 -48 9 -84Z',mid)
    stroke('M-61 -66 Q-73 -58 -81 -31 M-37 -95 Q-58 -80 -60 -65 M-4 -79 Q5 -59 1 -30 M18 -77 L36 -46 M39 -82 Q82 -44 77 10')
    if (id===2) {
      cut('M-35 -65 Q-28 -113 43 -149 L34 -120 L92 -135 L77 -110 L127 -97 L95 -89 L119 -56 C69 -65 66 -99 31 -87 L49 -76 L1 -79 Q-28 -63 -34 -29Z',fill)
      p('M-23 -88 L19 -128 L5 -106 L52 -112 L46 -104 L89 -104 L74 -94 L34 -99Z',lit)
    }
    if(id===5) {
      cut('M33 -93 C70 -120 130 -73 119 -18 L134 -31 Q122 0 93 -6 Q110 7 128 5 Q113 45 78 32 Q100 9 65 -26 Q90 -15 91 -35 L56 -58Z')
      p('M52 -78 Q108 -91 108 -23 Q90 -53 66 -45 L74 -51Z',lit)
    }
  } else {
    cut('M6 -102 C-50 -123 -91 -72 -88 -11 Q-83 -17 -77 -26 L-84 -2 L-65 -8 Q-52 -16 -47 -37 Q-47 -14 -57 -8 L-30 -13 Q-21 -22 -20 -41 Q-12 -10 -22 2 Q-1 0 6 -31 Q14 -9 27 -7 L28 -29 Q30 -8 51 -4 L43 -24 Q67 -4 59 65 Q87 48 73 -10 L88 3 C77 -83 31 -107 6 -102Z')
    p('M-61 -72 L-70 -18 Q-62 -32 -52 -22 L-40 -54 L-40 -14 L-29 -21 L-21 -70 L-7 -38 L-7 -16 L1 -22 L7 -63 L21 -20 L23 -71 L34 -30 L48 -17 L47 -34 L62 -15 L53 -58Z',lit+'c7')
    stroke('M-50 -81 Q-60 -58 -60 -39 M-31 -93 Q-28 -47 -35 -25 M-13 -70 Q-9 -40 -1 -23 M13 -79 L27 -29 M38 -66 Q60 -47 63 -14')
    if(id===3) {
      cut('M10 -106 Q-11 -104 -19 -66 Q-33 -11 -61 -4 Q-13 3 -6 -38 C2 -9 33 -2 56 -5 Q12 -35 23 -70Z')
      p('M-14 -58 L-1 -84 L8 -37 L-1 -53 L-10 -24Z',lit)
    }
  }
  // A broken highlight wraps around the crown, with a hot rim at the sun-facing edge.
  p('M-95 -49 C-82 -77 -56 -90 -35 -93 L-51 -83 L-32 -86 L-44 -71 L-40 -65 L-62 -57 L-56 -66 L-75 -55 L-73 -62Z',edge+'bd')
  p('M-30 -79 L-19 -84 L-23 -70 L-34 -68Z M-14 -77 L2 -79 L8 -66 L-2 -69 L-3 -63 L-10 -68Z M14 -75 L37 -71 L42 -58 L23 -67 L21 -64Z',edge+'94')
  p('M51 -69 L64 -66 L76 -42 L59 -53 L62 -57Z M84 -46 L101 -35 L102 -26 L92 -32Z',edge+'85')
  stroke('M-103 -34 C-101 -99 -32 -151 33 -126',edge,4)
  stroke('M-98 -51 Q-67 -118 -6 -118 M-52 -90 Q-38 -95 -16 -94 M22 -108 Q48 -104 68 -77',lit,2)
  stroke('M-78 -56 L-68 -64 M-25 -78 L-19 -78',snow,2.4)
  oval(43,-58,3,2,edge)
  oval(-99,-18,2.4,5,edge)
}

function back(c, id) {
  const { p, line, oval } = pen(c)
  const [dark, shade, mid, lit, edge] = palette[id]
  const veil = line(0,-128,36,186,mid,shade,dark,mid)
  const lock = (d, paint=veil) => p(d,paint,dark,4.5)
  if(id===0) {
    lock('M51 -108 C96 -194 171 -113 171 -69 C173 -10 141 2 199 48 Q164 50 147 27 Q155 61 187 71 Q146 81 124 54 C127 93 168 98 192 115 Q136 133 100 86 Q111 117 151 147 Q87 135 75 38Z')
    p('M65 -111 Q139 -177 162 -65 Q143 -89 131 -95 Q152 -68 140 -11 L128 -40 L117 23 L113 -68Z',mid)
    p('M78 -108 Q109 -148 142 -114 L130 -116 L150 -97 Q107 -116 99 -68Z',lit)
    p('M125 -19 Q139 48 176 65 Q141 47 135 13Z M134 84 Q146 108 183 114 Q142 126 124 94Z',lit)
    p('M89 -118 Q173 -174 180 -76 C184 -28 159 2 204 23',null,lit,2)
  } else if (id===1 || id===4) {
    lock('M-61 -103 Q-126 -72 -104 47 Q-108 128 -152 168 L-108 151 L-130 197 L-74 173 L-48 259 L60 208 L121 228 L110 190 L167 201 Q126 159 123 119 L175 139 Q125 75 117 -12 L84 -88Z')
    p('M-86 -8 Q-94 95 -126 140 L-105 130 L-126 159 Q-86 130 -78 64Z M97 -22 Q85 71 132 143 L119 109 L146 122 Q116 86 114 13Z',mid)
    p('M-98 102 L-141 158 L-118 144Z M115 28 Q130 103 160 128 L137 114Z',lit)
  } else if(id===3) {
    for(const side of [-1,1]) {
      c.save()
      c.scale(side,1)
      lock('M69 -65 Q142 -101 130 -15 Q122 0 134 36 Q170 98 109 143 Q133 136 142 124 Q144 167 88 193 C99 109 45 103 65 46Z')
      p('M94 -18 C157 38 98 82 119 105 Q111 128 94 131 C100 98 80 78 92 52Z',mid)
      p('M113 4 Q150 47 118 82 L124 61 L112 74Z M94 146 L132 139 L105 162Z',lit)
      c.restore()
    }
  } else {
    lock('M-76 -77 Q-123 -33 -98 39 L-118 45 L-93 61 L-108 88 L-63 76 L-74 103 L-18 84 L29 112 L46 89 L105 119 L98 87 L133 91 L108 56 L139 56 L111 15 L91 -80Z')
  }
  lock(hairBase)
  oval(0,-5,101,93,shade)
  p('M-98 -17 Q-74 89 -50 142 L-54 112 Q-26 121 -27 134 L78 116 L109 75 L85 1Z',veil,dark,2)
  p('M-41 -124 Q-58 -176 -20 -145 Q12 -179 54 -109',null,dark,3)
  p('M-23 -123 Q4 -161 36 -149',null,edge,2)
}

function headgear(c,id) {
  const { p, line, oval, star, rect } = pen(c)
  const [dark,,mid,lit,edge] = palette[id], accent = CREW[id].color
  const silver=line(34,-80,98,-5,snow,'#b5d2e1','#435878')
  const black=line(63,-102,102,3,'#525777',ink,'#0c1326')
  const part=(d,color=black)=>p(d,color,ink,3.4)
  if(id===0) {
    part('M61 -109 L83 -177 L99 -153 L97 -114 L153 -137 L143 -100 L106 -83 L122 -45 L95 -67Z')
    p('M74 -118 L84 -161 L88 -154 L82 -121 L94 -114 L143 -131 L137 -123 L94 -101Z',gold)
    part('M78 -57 L121 -90 L122 -78 L102 -44 L123 -54 L108 -20 L89 -11Z',silver)
    part('M64 -40 L77 -70 L93 -16 L76 9Z')
    p('M75 -55 L84 -23 L77 -12 L69 -37Z',gold)
    p('M69 -36 L76 -54 L75 -30 L84 -22 L76 -14Z',snow)
    p('M48 -62 L90 -29 L86 -24 L44 -57Z M50 -46 L79 -22 L77 -16 L48 -39Z',gold,dark,1.8)
    star(74,-50,8,snow)
  }
  if(id===1) {
    // Twin swept vanes, blue crystal and a dark velvet headband.
    part('M-39 -126 Q52 -170 108 -60 L99 -21 L83 -46 Q59 -138 -39 -126')
    p('M-13 -131 Q57 -138 94 -54',null,'#80d8ff',4)
    part('M72 -58 L100 -160 L110 -150 L104 -82 L156 -131 L146 -85 L108 -38 L151 -43 L118 -7 L92 -17Z')
    part('M83 -61 L113 -146 L117 -132 L114 -103 L123 -110 L118 -83 L156 -117 L148 -90 L132 -78 L141 -80 L98 -40Z',silver)
    p('M99 -71 L113 -128 L111 -89 L97 -48 L148 -102 L126 -66 L133 -66 L103 -43Z','#effcff')
    part('M55 -68 L85 -80 L109 -46 L97 -9 L74 -14 L68 -42Z')
    part('M70 -57 L90 -67 L101 -39 L81 -22Z',accent)
    p('M70 -57 L89 -60 L83 -26Z M99 -37 L82 -25 L94 -49Z',snow)
    p('M76 -1 L101 -14 L91 14 L113 60 L88 50 L73 86 L66 66Z',black,ink,3)
    p('M96 4 L89 15 L106 52 L99 48Z M52 -37 L64 -51 L68 -47 L56 -33Z',accent)
    star(76,-58,10,'#fff')
  }
  if(id===2) {
    // Folded work hood and copper-lensed goggles.
    part('M-93 -24 L-112 52 L-97 79 L-114 128 L-161 92 L-159 31 L-133 -44Z')
    part('M76 -98 Q128 -89 139 -41 L157 82 L130 134 L90 103 L72 51 L101 -35Z')
    p('M111 -47 L133 12 L122 113 L103 69 L119 81Z M-128 -13 L-113 -19 L-136 60 L-131 88 L-151 67Z',gold)
    c.save()
    c.translate(-10,-101)
    c.rotate(.13)
    part('M-100 48 L-110 0 L-79 -32 L6 -34 L61 -48 L125 -21 L128 9 L42 14 L-58 16Z')
    for (const [x,s] of [[-53,.88],[35,1.15]]) {
      c.save()
      c.translate(x,0)
      c.scale(s,1)
      part('M-39 -33 L26 -40 L47 -19 L36 14 L-19 24 L-40 6Z',silver)
      part('M-34 -23 L23 -30 L37 -17 L30 8 L-19 15 L-31 1Z',line(-4,-28,7,16,'#612331','#db6321',gold))
      p('M-29 -21 L14 -26 L-23 1Z M0 -3 L22 -25 L30 -18Z','#fffea788')
      rect(-26,-11,8,4,snow)
      c.restore()
    }
    c.restore()
    part('M88 -10 L123 -22 L132 27 L96 41 L83 23Z',silver)
    part('M92 -1 L115 -13 L121 21 L98 30Z')
    p('M101 2 L111 -4 L114 11 L105 16Z',accent)
    p('M104 21 L81 75 L29 82',null,ink,5)
    oval(29,82,12,5,ink,silver,2,-.22)
  }
  if(id===3) {
    // Lifeguard's cap, stitched stripe, porcelain shell flowers.
    part('M-106 -67 L-134 -122 L-87 -168 L19 -189 L109 -153 L126 -114 L96 -65 Q8 -155 -106 -67Z',silver)
    p('M-125 -122 L-86 -163 L23 -184 L102 -152 L68 -146 L20 -157 L-31 -139 L11 -153 L49 -137 Q-36 -144 -125 -100Z',snow)
    part('M-114 -91 Q0 -166 105 -90 L90 -62 Q-3 -128 -109 -69Z')
    p('M-100 -91 Q-1 -152 100 -87 L94 -80 Q-3 -144 -101 -83Z',accent)
    part('M-53 -127 L-31 -154 L-6 -136 L-23 -101Z',snow)
    p('M-36 -143 L-24 -143 L-24 -133 L-14 -133 L-15 -122 L-25 -122 L-25 -112 L-36 -112 L-36 -122 L-46 -122 L-46 -133 L-36 -133Z','#f04754')
    for (const [x,y,r] of [[96,-39,24],[70,-21,14],[-96,-48,15]]) {
      c.save()
      c.translate(x,y)
      for(let j=0;j<5;j++) {
        c.rotate(1.257)
        oval(0,-r*.65,r*.43,r*.7,line(0,-r,0,0,snow,'#f98982'),dark,2.7)
      }
      oval(0,0,r*.34,r*.35,gold,dark,2)
      star(0,0,r*.3,snow)
      c.restore()
    }
    p('M94 -21 L86 20 L105 4 L112 25 L125 -11Z','#fa7376',dark,3)
  }
  if(id===4) {
    part('M-121 -40 L-103 -93 L-122 -144 L-32 -177 L52 -170 L139 -121 L126 -77 L159 -28 L143 -23 Q8 -132 -121 -40Z')
    p('M-113 -135 L-9 -169 L55 -159 L112 -134 L69 -140 L9 -120 L-81 -105Z',line(-42,-130,10,-84,'#725994','#31264c'))
    part('M-119 -59 Q-23 -153 139 -46 L153 -25 L124 -33 Q-6 -98 -114 -37Z',line(-25,-95,18,-31,mid,ink))
    p('M-93 -75 Q-11 -136 128 -49',null,gold,4)
    part('M50 -105 L113 -156 L99 -96 L144 -80 L95 -50 L92 -21 L68 -48Z',gold)
    part('M67 -95 L100 -130 L92 -86 L128 -80 L83 -54Z')
    oval(80,-71,29,29,black,gold,3)
    p('M80 -91 C42 -63 84 -34 99 -70 C96 -47 61 -42 59 -68 Q57 -91 80 -91Z',snow)
    star(81,-73,16,accent,.18)
    p('M80 -47 L81 -3 L103 -56 L98 4',null,gold,2.7)
    part('M81 -18 L91 1 L83 24 L72 2Z',accent)
    p('M81 -14 L81 15 L76 1Z',snow)
    star(98,4,13,gold)
    star(39,-95,10,snow)
  }
  if(id===5) {
    part('M57 -86 Q139 -91 140 -14 L139 31 L97 44 L87 -22 Q92 -69 57 -86')
    part('M80 -50 L125 -89 L140 -76 L115 -31Z',silver)
    part('M106 -73 L124 -116 L140 -119 L122 -67Z')
    part('M90 -34 L130 -47 L147 5 L132 44 L98 43 L79 17Z',gold)
    oval(111,1,27,35,black,ink,4,-.22)
    oval(112,1,19,24,ink,'#907a6c',4,-.22)
    p('M118 -21 L97 5 L108 5 L105 24 L127 -5 L115 -4Z',gold)
    part('M27 -57 L48 -64 L74 -37 L68 -27Z')
    part('M48 -60 L68 -80 L79 -71 L50 -40 L41 -47Z',snow)
    p('M-102 12 L-112 -1 L-118 38 L-91 53Z',gold,ink,4)
  }
}

export function drawHead(c,id,small=false,blink=false) {
  c.save()
  if (small) c.scale(1.04,1)
  features(c,id,small,blink)
  if (small) c.translate(0,-3)
  fringe(c,id,small)
  headgear(c,id)
  c.restore()
}

export function headLayer(id, behind, blink=false) {
  const img=canvas(444,448), c=img.getContext('2d')
  c.translate(222,198)
  if(behind) back(c,id)
  else drawHead(c,id,true,blink)
  return img
}

const portraits=new Map()
export function portrait(id,width=540) {
  if(!portraits.has(id))portraits.set(id,paintPortrait(id))
  const image=canvas(width,Math.round(width*7/6)),ctx=image.getContext('2d')
  ctx.imageSmoothingQuality='high'
  ctx.drawImage(portraits.get(id),0,0,image.width,image.height)
  return image
}

function paintPortrait(id) {
  const f = canvas(540,630), c=f.getContext('2d')
  const { p, line, oval, star, rect }=pen(c)
  const color=CREW[id].color
  c.scale(2,2)
  c.translate(130,131)
  c.rotate([-.105,.12,-.06,-.125,.065,-.15][id])
  if (id === 2) c.scale(-1,1)
  back(c,id)
  p('M-43 74 L37 61 L35 110 L69 143 L-11 185 L-72 136 L-38 110Z',line(12,78,5,146,'#852f4b','#ffbe99','#ffe6c3'),ink,3)
  p('M-162 204 Q-154 138 -83 123 L-78 89 L-44 119 L-14 138 L48 106 L83 81 L89 118 Q157 127 170 203Z',line(-90,100,95,160,'#546076',ink,'#2c3352'),ink,4)
  p('M-125 158 L-87 132 L-80 119 L-62 142 L-9 181 L-99 145Z M-11 164 L40 126 L83 95 L127 139 L93 132 L68 163 L49 157 L26 180Z',line(0,106,74,164,snow,'#bfd2dd','#61758f'),ink,2)
  p('M-68 100 L-49 111 L-14 146 L-67 124 L-104 105Z M-1 174 L-12 147 L47 110 L70 79 L79 116 L39 157Z',ink,ink,3)
  p('M-66 115 L-21 144 L-18 150 L-61 127Z M4 151 L37 128 L65 97 L56 122 L14 151Z',color)
  p('M63 147 L88 125 L135 145 L99 140 L70 169Z',color,ink,2)
  p('M31 146 L44 165 L30 183 L16 163Z',gold,ink,4)
  star(30,161,12,snow)
  if (id===3 || id===1) {
    p('M-89 79 L-41 121 L-17 132 L-11 171 L-71 139 L-144 165 L-102 115Z M-11 172 L32 128 L72 94 L71 116 L135 144 L79 136 L29 179Z',line(-75,71,58,155,'#95adc9',snow,'#bee0e8'),ink,3)
    p('M-77 124 L-19 153 L-43 129 L-47 133Z M-10 176 L72 121 L73 130 L13 180Z',color)
    p('M-41 117 L-15 132 L44 107 L39 122 L-10 158 L-41 132Z',ink)
    p('M-17 128 L-3 136 L-11 156 L-22 143Z',color,ink,2)
  } else if (id===2 || id===5) {
    p('M-147 101 L-103 94 L-36 128 L28 114 L88 72 L143 100 L101 129 L57 165 L-24 171 L-71 142Z',line(-50,88,106,150,id===2?'#f4b661':gold,id===2?'#815240':'#ff7932',ink),ink,4)
    p('M-122 105 L-45 135 L37 126 L89 85 L48 143 L-25 149Z',ink)
    p('M-103 127 L-45 144 L-22 177 L-94 150Z M66 137 L86 124 L80 146 L65 155Z',color,ink,2)
    p('M0 133 L17 129 L30 157 L6 165Z',snow,ink,3)
  } else if (id===4) {
    p('M-115 80 L-39 113 L-14 152 L91 65 L146 83 L97 122 L-10 170 L-59 141Z',line(-10,90,37,149,'#8056bd',ink,'#60468a'),ink,4)
    p('M-104 97 L-30 148 L-7 158 L111 84',null,gold,3.2)
    star(-10,148,23,gold)
  }
  drawHead(c,id)
  return f
}

// All cloud edges are drawn at the viewport size. No aspect-stretched scene bitmap.
export function sky(w,h){
  const unit = Math.min(w,h), art = [];
  const svg = (x,y,width,box,body,opacity=1) => art.push(
    `<svg style="width:${width}px;left:${x}px;top:${y}px;opacity:${opacity}" viewBox="${box}">${body}</svg>`);
  const sun=unit*.156;
  art.push(`<div class="sun" style="top:${h*.211}px;left:${w*.145-sun*.5}px;width:${sun}px;height:${sun}px"></div>`);
  function cloud(x,y,l,alpha) {
    svg(x*w,y*h,unit*l,"0 0 204 55",`<path fill="#fffef0" d="M1 44q5-11 32-10 6-20 28-11 14-35 54-17 14 6 17 20 22-8 29 9 26-1 42 9Z"/>
    <path fill="#e1f7ff" d="M2 44q19-8 47-4 10-18 33-8 31-31 55 5 34-3 64 7Z"/>
    <path stroke="#fffef0" stroke-width="3" stroke-linecap="round" d="M35 51h84m22 0h29"/>`,alpha);
  }
  cloud(-.12,.22,.52,.55);cloud(.78,.12,.48,.66);cloud(.84,.39,.35,.69);
  cloud(.36,.13,.21,.38);cloud(-.23,.51,.48,.7);cloud(.12,.62,.3,.42);
  for(const [x,y,s] of [[.34,.23,1],[.37,.206,.69],[.399,.241,.55],[.8,.67,.78],[.833,.645,.7]]) {
    svg(w*x,h*y,s*unit*.038,"0 0 32 14",'<path fill="none" stroke="#276498" stroke-width="3.5" stroke-linecap="round" d="M1 3q10 0 15 9Q20 1 31 1"/>',.85);
  }
  for(const [x,y,a] of [[.06,.355,1],[.38,.32,.86],[.13,.134,.6],[.7,.17,.72],[.456,.469,.74],[.91,.49,1],[.37,.676,.68],[.57,.08,.57],[.15,.722,1],[.55,.56,.72],[.94,.224,.56]]) {
    svg(w*x,h*y,unit*.024*a,"0 0 20 28",'<path fill="#fffbd5" d="M10 0Q12 13 20 14 12 15 10 28 8 15 0 14 8 13 10 0"/>');
  }
  // Mist beyond the route, then three banks of lit clouds.
  let scene="";
  for(let i=0;i<2;i++){
    const dx=unit*.13;
    let d=`M-50 ${h} `;
    for(let j=-1;j<=w/dx+2;j++){
      const x=dx*j,y=h*(.70+i*.072)+unit*(.066*Math.sin(j*8.7+i)-.18*Math.abs(x/w-.5));
      d+=`L${x} ${y}l${dx*.33} ${-dx*(.35+.25*Math.sin(j*2.2))}l${dx*.35} ${dx*.36}`;
    }
    scene+=`<path d="${d}L${w+dx} ${h}Z" fill="${i?"#70bbcb":"#87c8db"}" opacity=".38"/>`;
  }
  let seed=72;
  const rand=()=> (seed=seed*16807%2147483647)/2147483647;
  const banks=[["#dcf7fa","#b6e5ef"],["#fffbe5","#e3f5f1"],["#fff3d4","#fffbe9"]];
  for(const [level,[rim,fill]] of banks.entries()){
    let d="";
    for(let x=-unit*.05;x<w+unit*.12;){
      const r=unit*(.061+rand()*.084),y=h*(.75+level*.091)+unit*(rand()*.047-.39*Math.pow(Math.abs(x/w-.5),1.52));
      d+=`M${x-r} ${h+1}V${y}a${r} ${r} 0 0 1 ${2*r} 0V${h+1}Z`;
      x+=r*(.67+rand()*.58);
    }
    scene+=`<path fill="${rim}" d="${d}"/><path fill="${fill}" transform="translate(0 ${unit*.022})" d="${d}"/>`;
  }
  svg(0,0,w,`0 0 ${w} ${h}`,scene);
  return art.join("");
}

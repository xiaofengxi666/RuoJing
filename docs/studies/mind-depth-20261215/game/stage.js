import {courier,letter} from "./courier.js";
import {island} from "./island.js";
import {sky} from "./sky.js";

const $ = id => document.getElementById(id);
const clamp = x => Math.max(0, Math.min(x, 1));
const smooth = x => clamp(x)**2 * (3 - 2*clamp(x));
const lerp = (a,b,p) => a+(b-a)*p;
const move = (node,x,y,s=1) => node.style.transform=`translate(${x}px,${y}px) scale(${s})`;
const show = (node,alpha) => {node.hidden=alpha<=0; node.style.opacity=alpha};
const short = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export function stage(mail){
  $("balloon").innerHTML=courier;
  $("letter").innerHTML=letter;
  $("spark").innerHTML=`<svg width="1" height="1">${Array.from({length:9},(_,i)=>
    `<path transform="rotate(${i*40})" fill="${i%2?"#ffbe2c":"#fffdeb"}" d="M0-44l3 9-3 10-3-10Z"/>`).join("")}</svg>`;
  const ports=mail.map((count,i)=>{
    const port=document.createElement("div");
    port.className="port";
    port.dataset.station=i+1;
    port.innerHTML=island(i)+`<div class="tag"><svg class="icon" viewBox="0 0 52 38"><use href="#mail"/></svg><span></span><b>${count}</b>封</div>`;
    $("ports").append(port);
    return {port, land:port.firstElementChild, tag:port.lastElementChild};
  });
  let hero,near,far,font,gap,width,height;
  function resize(mode){
    const w=innerWidth,h=innerHeight;
    if(w!==width||h!==height) $("air").innerHTML=sky(w,h);
    width=w; height=h;
    const playing=mode==="game";
    const top=document.querySelector(playing?"#progress":"section:not([hidden]) header").getBoundingClientRect().bottom+10;
    const bottom=document.querySelector("section:not([hidden]) footer").getBoundingClientRect().top-6;
    gap=Math.max(130,bottom-top);
    const wide=w>gap*1.42;
    const sw=Math.min(w,gap*(gap<300?2.66:2.06)), mid=w/2;
    font=Math.min(24,Math.max(gap<300?12:14,Math.min(w*.044,gap*.041)));
    if(!playing){
      const d=Math.min(sw*.475,gap*.597);
      hero={x:mid,y:top+gap*.505,w:d};
      near={x:mid-sw*.355,y:top+gap*.63,w:Math.min(sw*.29,gap*.37)};
      far={x:mid+sw*.348,y:top+gap*.358,w:near.w*.75};
      $("pathline").setAttribute("d","");
      return;
    }
    if(wide){
      hero={x:mid-sw*.265,y:top+gap*.47,w:Math.min(sw*.35,gap*.54)};
      near={x:mid+sw*.104,y:top+gap*.626,w:Math.min(sw*.365,gap*.65)};
      far={x:mid+sw*.383,y:top+gap*.325,w:near.w*.415};
    }else{
      // Reserve two full sign heights between the HUD and the nearest roof.
      // Move the planes apart before reducing their relative sizes on short screens.
      const compact=clamp((w/gap-.69)*4.5);
      hero={x:w*.225,y:top+gap*.488,w:Math.min(w*.405,gap*.55)};
      near={x:w*.706,y:top+gap*(.695+.033*compact),w:Math.min(w*.544,gap*.47)};
      far={x:w*.635,y:top+gap*(.242-.027*compact),w:near.w*(.394-.024*compact)};
    }
    const a=far.x+far.w*.29,b=far.y+far.w*.14;
    const x=near.x+near.w*.29,y=near.y-near.w*.207;
    const bend=wide?w*.008:w*.12;
    $("pathline").setAttribute("d",`M${a} ${b} C${a+bend} ${b+gap*.085} ${x+bend} ${y-gap*.26} ${x} ${y}`);
  }

  function place(i,p,alpha,role,depth=1){
    const node=ports[i];
    if(!node) return;
    const {port,tag,land}=node, remote=role==="next";
    show(port,alpha);
    if(alpha<=0) return;
    port.style.zIndex=role==="now"?"2":"1";
    move(port,p.x,p.y);
    move(land,-p.w/2,-p.w*.495,p.w/260);
    land.style.opacity=.775+.225*depth;
    tag.hidden=!role;
    if(!role) return;
    if(tag.id!==role){
      tag.id=role;
      tag.classList.toggle("far",remote);
      tag.firstElementChild.style.display=remote?"none":"block";
      tag.querySelector("span").textContent=remote?"下站":i===mail.length-1?"末站":"本站";
    }
    tag.style.fontSize=font+"px";
    tag.style.transform=`translate(-50%,calc(-100% - ${p.w*.5+font*.72}px)) scale(${.845+.155*depth})`;
  }
  function draw(mode,n,time,action,drift){
    const playing=mode==="game", reduce=short(), t=action?.elapsed??0;
    const fly=action?clamp(t/action.flight):0;
    const go=action?clamp((t-action.depart)/action.travel):0;
    const sway=reduce||!action?0:Math.sin(time*1.8)*drift;
    const dy=sway-(reduce?0:Math.sin(fly*Math.PI)*hero.w*.035);
    move($("balloon"),hero.x-hero.w*.5,hero.y-hero.w*.785+dy,hero.w/200);
    const last=n===mail.length-1;
    for(const [i,{port,tag}] of ports.entries()){
      if(!playing||i<n||i>n+2) {port.hidden=true;tag.id=""}
    }
    $("letter").hidden=$("spark").hidden=true;
    $("trail").style.opacity=playing&&!last?String(1-Math.sin(Math.PI*go)):0;
    if(!playing) {
      place(mode==="home"?0:4,near,.95,"");
      place(1,far,.83,"",0);
      return;
    }
    // Depart in front of the clouds. The preview keeps its own house and sign
    // throughout the approach. Another preview enters only after the old stop has left.
    const leave=last?0:smooth(go/.55);
    const advance=reduce?(go>.6?1:0):smooth((go-.08)/.81);
    const enter=smooth((go-.71)/.29);
    const outgoing={
      x:near.x-(reduce?0:near.w*.25*leave),
      y:near.y+(reduce?0:near.w*.58*leave),
      w:near.w*(1+(reduce?0:.09*leave))
    };
    place(n,outgoing,1-leave,"now");
    const following={
      x:lerp(far.x,near.x,advance)+Math.sin(advance*Math.PI)*near.w*.104,
      y:lerp(far.y,near.y,advance),w:lerp(far.w,near.w,advance)
    };
    if(advance>.65) ports[n].tag.id="";
    place(n+1,following,1,advance>.65?"now":"next",advance);
    place(n+2,{...far,x:far.x+(reduce?0:(1-enter)*far.w*.38),w:far.w*(.81+.19*enter)},enter,"next",0);
    if(!action) return;
    const from=[hero.x+hero.w*.123, hero.y+hero.w*.505+dy];
    const box=[near.x-near.w*.303, near.y-near.w*.008];
    const point=action.send?box:[hero.x,hero.y+hero.w*.57+dy];
    if(action.send && fly<1){
      const size=Math.max(23,Math.min(58,hero.w*.22))*(1-.28*fly);
      const x=lerp(from[0],box[0],fly), y=lerp(from[1],box[1],fly)-Math.sin(fly*Math.PI)*hero.w*.24;
      $("letter").hidden=false;
      move($("letter"),x-size*.5,y-size*.36,size/52);
      $("letter").style.transform+=` rotate(${reduce?0:16*(2*fly-1)}deg)`;
    }
    const pop=clamp((t-action.flight)/.29);
    if(pop>0&&pop<1&&!reduce){
      show($("spark"),1-pop*pop);
      move($("spark"),point[0],point[1],(.5+pop)*Math.min(1.65,hero.w/150));
    }
    const feedback=$("feedback");
    const rise=action.send?pop:fly;
    const x=action.send?box[0]+near.w*.1:hero.x;
    const y=action.send?near.y+near.w*.35:hero.y+hero.w*.82+dy;
    feedback.style.transform=`translate(${x}px,${y+(1-rise)*9}px) translateX(-50%)`;
    feedback.style.opacity=String((action.send?clamp(pop*9):clamp(fly*5))*(1-smooth((go-.28)/.55)));
  }
  return {resize,draw};
}

import {bootstrapGame} from "./vendor/ruojing-bootstrap.js";
import {stage} from "./stage.js";

const $ = id => document.getElementById(id);
const mail = [1,5,2,4,1];
let mode="home", n=0, fuel=1, total=0, log=[], action=null;
let time=0, last=null, paused=false;

await bootstrapGame({
  inspect:()=>({
    phase:mode==="game"?"playing":mode, completed:n, fuel, total,
    current:mail[n]??null, next:mail[n+1]??null,
    motion:!action?"idle":!action.committed?"acting":action.elapsed<action.depart?"receipt":"travel"
  }),
  onSuspend(){paused=true; last=null},
  async init({tuning,audio}){
    const scene=stage(mail);
    await audio.prepare();
    function show(next){
      mode=next;
      for(const name of ["home","game","end"]) $(name).hidden=mode!==name;
      scene.resize(mode);
    }
    function hud(){
      $("fuel").textContent=fuel+"/2";
      $("tank").innerHTML=[0,1].map(i=>`<i class="${i<fuel?"full":""}"></i>`).join("");
      $("total").textContent=total;
    }
    function controls(){
      $("stop").textContent=`第 ${n+1} / ${mail.length} 站`;
      $("route").innerHTML=mail.map((_,i)=>`<i class="${i===n?"active":i>n?"":log[i]?"sent":"skipped"}"></i>`).join("");
      $("progress").setAttribute("aria-label",`第${n+1}站，本站${mail[n]}封，${n<4?"下站"+mail[n+1]+"封":"最后一站"}`);
      $("send").textContent=`投递 ${mail[n]} 封`;
      $("cost").textContent=fuel?"消耗 1 格燃料":"燃料不足";
      $("gain").textContent=fuel===2?"燃料已满":"补充 1 格燃料";
      $("hint").textContent=!fuel?"没有燃料，跳过本站可补油":fuel===2?"燃料已满，跳过不会增加燃料":n===4?"最后一站":"每站选一次，燃料上限 2 格";
      $("game").classList.remove("busy");
      $("k1").disabled=!fuel;
      $("k2").disabled=false;
      for(const id of ["k1","k2"]) $(id).classList.remove("chosen");
    }
    function start(){
      if(mode==="game") return;
      n=total=0; fuel=1; log=[]; action=null;
      $("feedback").textContent="";
      $("record").replaceChildren();
      hud(); controls(); show("game");
      scene.draw(mode,n,time,null,tuning.drift);
      audio.startMusic(); audio.play(392);
    }
    function choose(send){
      if(mode!=="game"||action||paused) return;
      if(send&&!fuel){audio.play(180);return}
      const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
      const flight = reduced ? .14 : send ? tuning.flight : .16;
      const depart = flight + (send ? .17 : .19);
      const travel = reduced ? .24 : tuning.travel;
      action={send,elapsed:0,flight,depart,travel,committed:false};
      $("game").classList.add("busy");
      $(send?"k1":"k2").classList.add("chosen");
      $("k1").disabled=$("k2").disabled=true;
      $("feedback").style.opacity="0";
      $("feedback").textContent=send?`送达 ${mail[n]} 封`:fuel===2?"燃料已满":"燃料 +1";
      $("hint").textContent=send?`正在投递 ${mail[n]} 封…`:`跳过本站 ${mail[n]} 封`;
      audio.play(send?523:330);
    }
    function advance(dt){
      if(!action) return;
      action.elapsed+=dt;
      const {elapsed,send,flight,depart,travel}=action;
      if(elapsed>=flight&&!action.committed){
        action.committed=true;
        log.push(send?mail[n]:0);
        total+=log[n];
        fuel=send?fuel-1:Math.min(2,fuel+1);
        hud();
        $("hint").textContent=send?`第 ${n+1} 站已送达 ${mail[n]} 封`:`第 ${n+1} 站已跳过 ${mail[n]} 封`;
        audio.play(send?784:440);
      }
      if(elapsed>=depart && n<mail.length-1 && !action.travelling){
        action.travelling=true;
        $("stop").textContent=`飞往第 ${n+2} 站`;
        $("send").textContent="投递全部";
      }
      if(elapsed<depart+(n===mail.length-1 ? .43 : travel)) return;
      action=null;
      $("feedback").textContent="";
      n++;
      if(n<mail.length){controls();return}
      $("result").textContent=`送达${total}封`;
      $("record").innerHTML=log.map((v,i)=>`<span>第${i+1}站<b class="${v?"":"skip"}">${v?"+"+v+" 封":"跳过"}</b></span>`).join("");
      show("end");
      audio.play(1046);
    }
    const events=new AbortController();
    const listen=(target,name,fn)=>target.addEventListener(name,fn,{signal:events.signal});
    listen($("mute"),"click",()=>{
      audio.mute(!audio.muted);
      $("mute").classList.toggle("off",audio.muted);
      $("mute").setAttribute("aria-label",audio.muted?"开启声音":"关闭声音");
      $("mute").setAttribute("aria-pressed",String(audio.muted));
    });
    for(const id of ["start","replay"]) listen($(id),"click",start);
    for(const id of ["k1","k2"]) listen($(id),"click",()=>choose(id==="k1"));
    listen(window,"keydown",e=>{
      if(e.ctrlKey||e.metaKey||e.altKey||!["Enter","1","2"].includes(e.key)) return;
      if(e.key==="Enter"&&e.target instanceof HTMLButtonElement&&mode==="game") return;
      e.preventDefault();
      if(e.repeat) return;
      if(e.key==="Enter") start(); else choose(e.key==="1");
    });
    listen(window,"resize",()=>{scene.resize(mode);scene.draw(mode,n,time,action,tuning.drift)});
    listen(window,"focus",()=>{paused=document.hidden;last=null});
    listen(document,"visibilitychange",()=>{paused=document.hidden;last=null});
    show("home");
    let frame;
    function draw(ms){
      frame=requestAnimationFrame(draw);
      if(paused) return;
      const dt=last===null?0:Math.max(0,(ms-last)/1000);
      time+=dt; last=ms;
      const moving=!!action;
      advance(dt);
      if(moving) scene.draw(mode,n,time,action,tuning.drift);
      const y=action||matchMedia("(prefers-reduced-motion: reduce)").matches?0:Math.sin(time*1.8)*tuning.drift;
      $("balloon").style.translate="0 "+y+"px";
    }
    scene.draw(mode,n,time,null,tuning.drift);
    frame=requestAnimationFrame(draw);
    return ()=>{cancelAnimationFrame(frame);events.abort()};
  }
});

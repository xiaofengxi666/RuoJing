// This module is appended to the study copy of the original canvas renderer.
let board;
const nowLabel=document.getElementById('here'), nextLabel=document.getElementById('onward');
const controls=document.querySelector('#game section');
new ResizeObserver(()=>{board=null}).observe(controls);
function routeLayout(){
  const w=innerWidth,h=innerHeight, wide=w>=1.21*h;
  const feedback=document.getElementById('feedback');
  const top=h<=460?60:parseFloat(getComputedStyle(feedback).top)+(h<=660?34:46);
  const bottom=controls.getBoundingClientRect().top-14;
  const field=bottom-top;
  const scale=Math.min(w/(wide?389:224),field/(wide?156:207));
  const y=top+field*(wide?.64:.73);
  return {w,h,wide,scale,x:w*(wide?.558:.71),y,fx:w*(wide?.819:.71),
          fy:top+field*(wide?.43:.19),bx:w*(wide?.235:.238),by:top+field*(wide?.52:.515)};
}
function drawRoute(ms,t,state,tuning){
  if(!board||board.w!==innerWidth||board.h!==innerHeight) board=routeLayout();
  const {w,h,x,y,fx,fy,wide,scale:s,bx,by}=board;
  const p=Math.max(0,Math.min(1,(ms-state.stamp)/tuning.flight_ms));
  const X=x+Math.min(20,tuning.island_shift*s)*(1-p)**3,Y=y+Math.sin(t*1.4)*2*s;
  const B=by+tuning.bob_height*s*Math.sin(t*1.7),F=fy+Math.cos(t*1.2)*s;
  const unitX=w/W,unitY=h/H;
  function sprite(cx,cy,scale,paint){
    c.save();c.translate(Math.round(cx/unitX),Math.round(cy/unitY));
    c.scale(scale/unitX,scale/unitY);paint();c.restore();
  }
  function trail(path,color){
    c.save();c.scale(1/unitX,1/unitY);c.beginPath();path();c.lineCap='round';
    c.setLineDash([Math.max(2,s),Math.max(7,s*4)]);c.strokeStyle=color;c.lineWidth=Math.max(2,s*1.45);c.stroke();c.restore();
  }
  if(station<4){
    const q=.55*s;
    trail(()=>{c.moveTo(X+28*s,Y-14*s);
      c.bezierCurveTo(wide?X+73*s:w*.96,Y-49*s,wide?fx-22*s:w*.995,F+18*s,fx,F)},'#357598');
    station++;sprite(fx,F,q,()=>island(t));station--;
    nextLabel.style.left=(wide?fx:fx-q*50-10)+'px';
    nextLabel.style.top=(wide?F-65*q:F-9*q)+'px';
    nextLabel.classList.toggle('side',!wide);
  }
  trail(()=>{c.moveTo(bx+14*s,B+47*s);
    c.bezierCurveTo(bx+45*s,B+59*s,X-74*s,Y-55*s,X-36*s,Y-20*s)},'#22537d');
  sprite(X,Y,s,()=>island(t));sprite(bx,B,1.12*s,balloon);
  nowLabel.style.left=X+'px';nowLabel.style.top=(Y-64*s)+'px';
  if(p<1&&state.choice){
    if(state.choice===1){
      sprite(bx+(X-bx-35*s)*p,B+42*s+(Y-B-60*s)*p-tuning.arc_height*s*Math.sin(p*Math.PI),s,()=>letter(-12,-8));
    }else{
      sprite(bx,B,s,()=>{for(let j=0;j<5;j++)dot(-19+j*9,53-60*p+(j%2)*6,2,3,gold)});
    }
  }
}

// The painting never changes game state. All measurements are in world units.
function createPostcard(canvas) {
  'use strict';
  const c = canvas.getContext('2d', { alpha: false });
  const { sin, cos, PI } = Math, TAU = 2 * PI;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const clamp = n => Math.max(0, Math.min(n, 1));
  const noise = i => { const n = sin(i * 234.381) * 42317; return n - Math.floor(n); };
  function gradient(y1, y2, ...colors) {
    const g = c.createLinearGradient(0, y1, 0, y2);
    colors.forEach((v, i) => g.addColorStop(i / (colors.length - 1), v));
    return g;
  }
  function ellipse(x, y, rx, ry, color, angle = 0) {
    c.fillStyle = color; c.beginPath(); c.ellipse(x, y, rx, ry, angle, 0, TAU); c.fill();
  }
  function glow(x, y, r, color) {
    const g = c.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, color); g.addColorStop(1, color.slice(0, 7) + '00');
    ellipse(x, y, r, r, g);
  }
  function path(points, color, width = 0) {
    c.beginPath(); c.moveTo(...points[0]);
    for (let i = 1; i < points.length; i++) c.lineTo(...points[i]);
    if (width) { c.strokeStyle = color; c.lineWidth = width; c.stroke(); }
    else { c.closePath(); c.fillStyle = color; c.fill(); }
  }
  function shine(x, y, r, tint) {
    path([[x, y-r], [x+r*.23,y-r*.23], [x+r*.8,y], [x+r*.23,y+r*.23],
      [x,y+r], [x-r*.23,y+r*.23], [x-r*.8,y], [x-r*.23,y-r*.23]], tint);
  }
  function cloud(x, y, size, tint) {
    c.save(); c.translate(x, y); c.scale(size, size);
    for (const row of [[0,0,76,5],[-29,-3,21,8],[28,-4,28,11],[-6,-10,22,12],[52,9,28,1.5],[-32,11,40,2]]) {
      ellipse(...row, tint);
    }
    c.restore();
  }
  const backdrop = document.createElement('canvas');
  backdrop.width = canvas.width; backdrop.height = canvas.height;
  const paintSky = () => {
    c.fillStyle = gradient(0,418,'#142651','#294579','#6c76a2','#f5a88c','#ffdaae');
    c.fillRect(0,0,720,418);
    glow(530,135,176,'#75dfeb44');
    glow(160,260,230,'#eaace33c');
    for (let i=0;i<112;i++) {
      const x = 720 * noise(i+2), y = 245 * noise(i+400);
      ellipse(x, y, noise(i*13)*1.1+.3, .9, '#dbf7ff88');
      if (i%14 === 0) shine(x,y,4+(i%3),'#d6f3ffab');
    }
    const ribbon = c.createLinearGradient(0,0,720,0);
    ribbon.addColorStop(0,'#2680ad00'); ribbon.addColorStop(.4,'#61f6dc22'); ribbon.addColorStop(1,'#00d6ed00');
    for (let i=0;i<5;i++) {
      c.beginPath(); c.moveTo(0,95 + i*12); c.bezierCurveTo(230,196,440,26 + i*13,740,69);
      c.bezierCurveTo(450,17,260,131,0,86+i*5);
      c.fillStyle = ribbon; c.fill();
    }
    backdrop.getContext('2d').drawImage(canvas,0,0);
  };
  const terrain = (base, height, shade, seed) => {
    const points = [[-110,500]];
    for (let i=0;i<45;i++) {
      const x=-110+i*22;
      points.push([x,base - height * (noise(33*i+seed)*.64+.36*sin(.025*x+seed))]);
    }
    points.push([875,500]);
    path(points, shade);
  };
  function mountainSky(now, camera) {
    c.drawImage(backdrop,0,0,720,418);
    c.save(); c.translate(-camera.x*.08, -camera.y*.06);
    glow(555,116,114,'#e1faff5c');
    ellipse(555,116,44,44,gradient(72,160,'#fffce0','#ffdaa9'));
    for (const moon of [[535,106,9,7],[570,139,8,6],[548,91,4,3],[533,119,3,2],[564,90,5,5]]) {
      ellipse(...moon,'#eca68d45');
    }
    c.beginPath(); c.ellipse(555,116,56,56,0,0,TAU); c.strokeStyle='#fff5bd44'; c.lineWidth=1; c.stroke();
    cloud(558,149,1.3,'#9ba1bd');
    cloud(469,139,.6,'#8da5bf');
    cloud(119,155,.82,'#7987ae');
    cloud(266,194,1.4,'#8e93b4');
    c.restore();
    c.save(); c.translate(-camera.x*.15,-camera.y*.11);
    terrain(267,59,'#626897',17);
    terrain(295,65,'#495882',24);
    for (let i=0;i<15;i++) {
      const x=850*noise(i+105), y=257+noise(i+16)*75, s=.3+noise(i+54)*.75;
      c.save(); c.translate(x,y); c.scale(s,s);
      path([[-22,0],[0,-63],[31,0]],'#3d5179');
      path([[0,-63],[9,-6],[-11,-23]],'#64739b');
      c.restore();
    }
    cloud(150,280,1.2,'#8f86a4'); cloud(473,293,1.8,'#897fa2');
    terrain(347,85,'#374b71',38);
    terrain(390,61,'#293751',105);
    for (let i=0;i<28;i++) {
      const x = noise(i+300)*850, y = 337 + noise(i*2+322)*42;
      c.fillStyle = '#f0c99688'; c.fillRect(x,y,2.5,3);
    }
    c.restore();
    const drift = 9 * sin(now/4200);
    cloud(305+drift,380,1.4,'#555674');
    cloud(449-drift,405,2,'#4c506d');
    glow(340,425,145,'#d490a366');
  }
  function tree(x, y, size) {
    c.save(); c.translate(x, y); c.scale(size,size);
    path([[0,0],[0,-46]],'#202d4f',4);
    for (let i=0;i<3;i++) {
      const w=18-i*4;
      path([[-w,-12-i*14],[0,-46-i*11],[w,-12-i*14]],i===2?'#46808b':'#2d576c');
      path([[0,-46-i*11],[w,-12-i*14],[0,-19-i*13]],'#203c56');
    }
    c.restore();
  }
  function island(x, y, mirror, t, won) {
    c.save(); c.translate(x,y); if (mirror) c.scale(-1,1);
    path([[-125,0],[64,0],[47,52],[12,88],[-8,113],[-76,77]],gradient(0,92,'#29435b','#11192f'));
    for(let i=0;i<8;i++) {
      const a=i*20-100;
      path([[a,10],[a+24,8],[a*.52,47+noise(i+150)*55]],i%2?'#273a55':'#172b45');
    }
    path([[-124,-2],[60,-2],[66,5],[56,15],[-126,15]],'#1f3049');
    path([[-125,-5],[56,-5],[65,1],[57,6],[-114,7]],'#4ca299');
    path([[-125,-5],[56,-5],[65,1],[-126,1]],'#a1e4bb');
    for(let i=0;i<10;i++) {
      const a=61-i*15, h=5+noise(i+100)*22;
      c.fillStyle=i%2?'#2e726f':'#45958c'; c.fillRect(a-4,1,5,h);
      ellipse(a-1.5,h,2.5,4,'#72bb91');
    }
    tree(-94,0,1.25); tree(-62,0,.72);
    for(let i=0;i<14;i++) {
      const a = -96+noise(63+i)*140;
      path([[a,-5],[a-4,-12],[a,-9],[a+3,-17],[a+5,-5]],'#71bc9d');
    }
    if (mirror) {
      c.translate(-38,0);
      path([[-16,-5],[-9,-60],[9,-60],[16,-5]],'#ffe6bc');
      path([[2,-5],[5,-60],[10,-60],[16,-5]],'#d7957a');
      path([[-12,-26],[-11,-39],[12,-39],[13,-26]],'#de6d52');
      c.fillStyle='#314567'; c.fillRect(-14,-62,28,5); c.fillRect(-10,-79,20,17);
      c.fillStyle='#ffe7a1'; c.fillRect(-7,-77,14,12);
      path([[-15,-79],[0,-94],[15,-79]],'#df6756');
      path([[0,-92],[0,-104]],'#382e52',1.8);
      ellipse(0,-104,2.7,2.7,'#fee2a5');
      path([[0,-70],[95,-99+6*sin(t/890)],[92,-49+6*sin(t/890)]],'#ffdd842c');
      glow(0,-70,won?72:34,'#ffca679e');
      c.fillStyle='#283854'; c.fillRect(-4,-17,8,12);
    } else {
      path([[-43,-2],[-43,-62]],'#332e51',3);
      path([[-43,-62],[-9,-58+3*sin(t/325)],[-20,-50],[-7,-40],[-43,-43]],'#ef785a');
      path([[-43,-62],[-9,-58+3*sin(t/325)]],'#ffbf83',2);
      ellipse(-43,-64,3,3,'#ffdf99');
    }
    c.restore();
  }
  function courier(x,y, angle,time,squash, wings) {
    c.save(); c.translate(x,y); c.rotate(angle);
    c.scale(1+squash*.22,1-squash*.22);
    path([[-7,1],[-25,1+4*sin(time/120)],[-36,-2],[-28,5],[-38,9],[-16,8],[-5,6]],'#ff805f');
    ellipse(-5,15,4,3,'#172946'); ellipse(6,15,4,3,'#172946');
    ellipse(0,7,10,9,'#448695');
    if (wings) {
      path([[-3,4],[-30,-14],[-25,0],[-18,3]],'#d4fff1');
      path([[-2,1],[-19,-19],[-17,-6]],'#78eadc');
    }
    c.fillStyle='#ffd99a'; c.fillRect(-10,4,12,8);
    path([[-10,4],[-4,9],[2,4]],'#c27d4e',1);
    ellipse(0,1,12,3,'#ee7059');
    ellipse(0,-10,14,13,'#fff1ce');
    path([[-12,-14],[-9,-28],[-2,-19]],'#fff2c8');
    path([[6,-19],[12,-26],[12,-11]],'#ffe3ab');
    ellipse(4,-8,11,8,'#213250');
    ellipse(1,-8,1.8,3.5,'#9cffe4'); ellipse(9,-8,1.7,3.4,'#9cffe4');
    ellipse(-10,-7,4,5,'#ffa979'); ellipse(-10,-7,1.6,2.6,'#fff6bf');
    c.restore();
  }
  function burst(x,y,age,color,size) {
    if (reduce || age<0 || age>570) return;
    const k=age/570;
    c.save(); c.globalAlpha=1-k;
    for (let i=0;i<14;i++) {
      const a=i*TAU/14, r=(1-(1-k)**2)*size*(.4+noise(i+200));
      shine(x+r*cos(a),y+r*sin(a)+20*k*k,3+noise(i+51)*4,color);
    }
    c.restore();
  }
  c.setTransform(2,0,0,2,0,0); c.lineCap='round'; c.lineJoin='round';
  paintSky();
  return (now, s, p, camera, ring, goal, tolerance) => {
    const time = reduce ? 0 : now;
    mountainSky(time,camera);
    const ox=105, oy=309, rx=ox+ring.x, ry=oy+ring.y, px=ox+p.x, py=oy+p.y;
    const color=s.ring?'#8affda':'#ffe490';
    island(ox,oy+18,false,time,false);
    island(ox+goal.x,oy+18,true,time,s.phase==='won');
    // Guides match the physical landing tolerance even when the columns vary.
    ellipse(ox+goal.x,oy+15,goal.width/2,5,s.land?'#a8ffdc':'#fde4a7');
    ellipse(ox,oy+15,36,4,'#68ad98');
    for(let i=1;i<20;i++) {
      const t = i/20;
      ellipse(ox+goal.x*t,oy-720*t*(1-t),1.7,1.7,'#ffedbd85');
    }
    const r = Math.max(7,tolerance);
    glow(rx,ry,62,s.ring?'#7cffe855':'#ffb24e55');
    c.beginPath(); c.ellipse(rx,ry,15,r+3,-.15,0,TAU); c.strokeStyle=color; c.lineWidth=3; c.stroke();
    c.beginPath(); c.ellipse(rx,ry,22,r+9,-.15,0,TAU); c.strokeStyle=color+'77'; c.lineWidth=1; c.stroke();
    shine(rx,ry,9+sin(time/270),color); shine(rx+19,ry-r-4,5,color); shine(rx-17,ry+r,4,color);
    if (s.ringAt>=0) burst(rx,ry,now-s.ringAt,color,58);
    for(const dot of s.trail) {
      const k=clamp((s.seconds-dot.t)*2);
      ellipse(ox+dot.x,oy+dot.y,3.6-2*k,3.6-2*k,s.ring?'#89ffe2df':'#e8faffcc');
    }
    if (s.boostAt>=0) burst(px,py+8,now-s.boostAt,'#a7f8fb',34);
    const done = s.endAt>=0, age = done ? now-s.endAt : -1;
    const press = done && !reduce ? Math.max(0,1-age/250) * Math.sin(clamp(age/250)*PI) : 0;
    if (done) burst(px,py,age,s.phase==='won'?'#ffe785':'#b7c3fc',46);
    if (s.land || s.phase==='ready') ellipse(px,py+14,17+press*5,3,'#13294165');
    const fall = done && !s.land ? 61 * clamp(age/380)**2 : 0;
    courier(px,py+fall+(s.phase==='ready'?1.6*sin(time/298):0),Math.atan2(s.vy,s.vx||425)*.36,
        time,press,s.boosted && !done);
  };
}

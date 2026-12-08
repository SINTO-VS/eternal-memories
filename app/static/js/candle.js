(() => {
"use strict";
const $ = (s) => document.querySelector(s);
/* ---------- candle scene (canvas) ---------- */
const cv=$('#cv');
if(!cv)return;
const cx=cv.getContext('2d'),W=420,H=580,CX=210,TOP=345,BASE=515,WX=CX+3,WY=TOP-26;
const dpr=Math.min(window.devicePixelRatio||1,2);
function syncCanvas(){
 const targetW=Math.round(W*dpr),targetH=Math.round(H*dpr);
 if(cv.width!==targetW||cv.height!==targetH){cv.width=targetW;cv.height=targetH}
 cx.setTransform(dpr,0,0,dpr,0,0);
}
syncCanvas();
const RM=matchMedia('(prefers-reduced-motion: reduce)').matches;
const cl=(v,a=0,b=1)=>Math.min(b,Math.max(a,v)),ez=t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2,lerp=(a,b,t)=>a+(b-a)*t;
let lit=false,cer=null,sparks=[],smoke=[],last=0,vis=true,busy=false,saved=null;

function flame(x,y,s,t,k,halo){
 if(s<=.01)return;
 const f=1+.05*Math.sin(t*9.1)+.03*Math.sin(t*15.7+1)+.02*Math.sin(t*23.3),
 h=82*s*k*f,w=25*s*k,sw=(Math.sin(t*2.3)*2.6+Math.sin(t*5.9)*1.3)*s*k;
 if(halo){const g=cx.createRadialGradient(x,y-h*.5,0,x,y-h*.5,205*k*(.55+.45*s));
  g.addColorStop(0,`rgba(255,175,70,${.42*s*f})`);g.addColorStop(.35,`rgba(255,120,30,${.13*s})`);g.addColorStop(1,'rgba(255,100,20,0)');
  cx.save();cx.globalCompositeOperation='lighter';cx.fillStyle=g;cx.fillRect(0,0,W,H);cx.restore()}
 const p=(hh,ww)=>{cx.beginPath();cx.moveTo(x,y);cx.bezierCurveTo(x-ww,y-hh*.28,x-ww*.55,y-hh*.74,x+sw*(hh/h),y-hh);cx.bezierCurveTo(x+ww*.55,y-hh*.74,x+ww,y-hh*.28,x,y);cx.closePath()};
 cx.save();cx.shadowColor='rgba(255,150,40,.85)';cx.shadowBlur=20*k;
 let g=cx.createLinearGradient(x,y,x,y-h);
 g.addColorStop(0,'rgba(80,120,255,.85)');g.addColorStop(.1,'rgba(255,196,90,.95)');g.addColorStop(.6,'rgba(255,140,35,.88)');g.addColorStop(1,'rgba(255,90,20,0)');
 cx.fillStyle=g;p(h,w);cx.fill();cx.restore();
 g=cx.createLinearGradient(x,y,x,y-h*.62);
 g.addColorStop(0,'rgba(255,255,240,.95)');g.addColorStop(.6,'rgba(255,225,150,.6)');g.addColorStop(1,'rgba(255,200,100,0)');
 cx.fillStyle=g;p(h*.62,w*.5);cx.fill();
}

function candle(s){
 let g=cx.createLinearGradient(CX-120,0,CX+120,0);
 g.addColorStop(0,'#3a2a12');g.addColorStop(.5,'#b08a45');g.addColorStop(1,'#33240f');
 cx.fillStyle=g;cx.beginPath();cx.ellipse(CX,BASE+10,118,24,0,0,7);cx.fill();
 cx.fillStyle='#17110a';cx.beginPath();cx.ellipse(CX,BASE+4,100,17,0,0,7);cx.fill();
 g=cx.createLinearGradient(CX-40,0,CX+40,0);
 ['#c8b992','#f3e9cf','#dccda8','#8e7e5e'].forEach((c,i)=>g.addColorStop(i/3,c));
 cx.save();cx.beginPath();cx.moveTo(CX-40,TOP);cx.lineTo(CX-40,BASE);cx.ellipse(CX,BASE,40,9,0,Math.PI,0,true);cx.lineTo(CX+40,TOP);cx.closePath();
 cx.fillStyle=g;cx.fill();cx.clip();
 if(s>0){const w=cx.createLinearGradient(0,TOP,0,TOP+140);w.addColorStop(0,`rgba(255,170,70,${.55*s})`);w.addColorStop(1,'rgba(255,170,70,0)');
  cx.globalCompositeOperation='lighter';cx.fillStyle=w;cx.fillRect(CX-40,TOP,80,140)}
 cx.restore();
 cx.fillStyle='#efe3c3';cx.beginPath();cx.ellipse(CX,TOP,40,9,0,0,7);cx.fill();
 const pg=cx.createRadialGradient(CX,TOP,2,CX,TOP,34);
 pg.addColorStop(0,`rgb(255,${(235-40*s)|0},${(180-90*s)|0})`);pg.addColorStop(1,`rgb(240,${(215-25*s)|0},${(160-50*s)|0})`);
 cx.fillStyle=pg;cx.beginPath();cx.ellipse(CX,TOP+1,32,6.5,0,0,7);cx.fill();
 cx.fillStyle='rgba(255,247,228,.5)';
 cx.fillRect(CX-37,TOP,7,40);cx.beginPath();cx.arc(CX-33.5,TOP+40,3.5,0,7);cx.fill();
 cx.fillRect(CX+24,TOP,6,24);cx.beginPath();cx.arc(CX+27,TOP+24,3,0,7);cx.fill();
 cx.strokeStyle='#241a12';cx.lineWidth=2.4;cx.lineCap='round';cx.beginPath();cx.moveTo(CX,TOP);cx.quadraticCurveTo(CX+1,TOP-14,WX,WY);cx.stroke();
 if(s>0){cx.fillStyle=`rgba(255,120,30,${.9*s})`;cx.beginPath();cx.arc(WX,WY,2.4,0,7);cx.fill()}
}

function match(x,y,t,mf,ang){
 const L=130,dx=Math.cos(ang)*L,dy=Math.sin(ang)*L;
 cx.save();cx.lineCap='round';
 cx.strokeStyle='rgba(0,0,0,.35)';cx.lineWidth=6;cx.beginPath();cx.moveTo(x+2,y+3);cx.lineTo(x+dx+2,y+dy+3);cx.stroke();
 cx.strokeStyle='#c9a26a';cx.lineWidth=5;cx.beginPath();cx.moveTo(x,y);cx.lineTo(x+dx,y+dy);cx.stroke();
 if(mf>0){cx.strokeStyle='#2a1a10';cx.beginPath();cx.moveTo(x,y);cx.lineTo(x+Math.cos(ang)*24*mf,y+Math.sin(ang)*24*mf);cx.stroke()}
 cx.fillStyle=mf>.3?'#1d1410':'#8a2414';cx.beginPath();cx.arc(x,y,5.5,0,7);cx.fill();
 cx.restore();
 flame(x,y-2,mf,t,.42,true);
}
const spark=(x,y,n)=>{for(let i=0;i<n;i++)sparks.push({x,y,vx:(Math.random()-.5)*90,vy:-30-Math.random()*70,l:1})};
const puff=(x,y)=>smoke.push({x,y,r:5,l:1,s:Math.random()*6});

let raf=0;
function run(){if(!raf&&vis&&!document.hidden)raf=requestAnimationFrame(frame)}
function frame(ts){
 raf=0;
 syncCanvas();
 const t=ts/1000,dt=Math.min(.05,Math.max(0,t-last));last=t;
 cx.clearRect(0,0,W,H);
 let s=lit?1:0,e=-1;
 if(cer!==null){e=t-cer;s=ez(cl((e-2.8)/1.6));if(e>5.4){cer=null;lit=true;s=1;done()}}
 candle(s);flame(WX,WY,s,t,1,true);
 if(cer!==null&&e>=0){
  const S={x:318,y:455},K={x:268,y:408},T={x:WX+9,y:WY+3},O={x:335,y:300};
  let x,y,mf=0,ang=1.15;
  if(e<.9){const u=ez(e/.9);x=lerp(S.x,K.x,u);y=lerp(S.y,K.y,u);if(e>.5&&Math.random()<.6)spark(x,y,2)}
  else if(e<1.4){x=K.x;y=K.y;mf=ez((e-.9)/.5)}
  else if(e<2.8){const u=ez((e-1.4)/1.4);x=lerp(K.x,T.x,u)+Math.sin(e*13)*.7;y=lerp(K.y,T.y,u)+Math.cos(e*11)*.6;mf=1;ang=lerp(1.15,.95,u)}
  else if(e<3.8){x=T.x;y=T.y;mf=1;ang=.95}
  else{const u=ez(cl((e-3.8)/1.6));x=lerp(T.x,O.x,u);y=lerp(T.y,O.y,u);mf=1-cl((e-4.1)/.5);ang=.95;if(mf<1&&e<5.1&&Math.random()<.4)puff(x,y-16)}
  match(x,y,t,mf,ang);
 }
 sparks=sparks.filter(p=>(p.l-=dt*1.8)>0);
 sparks.forEach(p=>{p.vy+=140*dt;p.x+=p.vx*dt;p.y+=p.vy*dt;cx.fillStyle=`rgba(255,${(150+p.l*90)|0},60,${p.l})`;cx.beginPath();cx.arc(p.x,p.y,1.4*p.l+.4,0,7);cx.fill()});
 smoke=smoke.filter(p=>(p.l-=dt*.45)>0);
 smoke.forEach(p=>{p.y-=26*dt;p.x+=Math.sin(t*2+p.s)*14*dt;p.r+=9*dt;const g=cx.createRadialGradient(p.x,p.y,0,p.x,p.y,p.r);g.addColorStop(0,`rgba(200,195,190,${.16*p.l})`);g.addColorStop(1,'rgba(200,195,190,0)');cx.fillStyle=g;cx.fillRect(p.x-p.r,p.y-p.r,p.r*2,p.r*2)});
 if(!RM||cer!==null||smoke.length||sparks.length)run();
}
run();
addEventListener('resize',()=>{syncCanvas();run()},{passive:true});
if('IntersectionObserver' in window)new IntersectionObserver(es=>{vis=es[0].isIntersecting;if(vis)run()}).observe(cv);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)run()});

/* ---------- candle lighting: real server, real wall ---------- */
const sec = $("#candle"), I = JSON.parse($("#i18n").textContent);
const L = () => (document.documentElement.lang === "ml" ? "ml" : "en");
const tx = (k, r) => { let s = (I[k] || {})[L()] || (I[k] || {}).en || k; for (const x in (r || {})) s = s.split("{" + x + "}").join(r[x]); return s; };
const wall = $("#wall"), btn = $("#go"), st = $("#st");
let curSt = "st_idle", lastBtn = "btn_light";
const setSt = (k) => { curSt = k; st.textContent = tx(k); };
function count() {
  const n = wall.children.length;
  $("#cc").textContent = n === 0 ? tx("wall_empty") : n === 1 ? tx("wall_one") : tx("wall_many", { n });
}
function candleEl(c) {
  const d = document.createElement("div"), f = document.createElement("i"), b = document.createElement("b"), s = document.createElement("span");
  d.className = "mc"; f.className = "mf"; b.className = "mb"; s.className = "mn";
  f.style.animationDelay = (-Math.random() * 2).toFixed(2) + "s";
  if (c.name) s.textContent = c.name; else { s.textContent = tx("anonymous"); s.dataset.anon = "1"; }
  d.append(f, b, s); return d;
}
async function loadWall() {
  try {
    const r = await fetch("/api/candles", { headers: { Accept: "application/json" } });
    if (!r.ok) return;
    const j = await r.json();
    wall.replaceChildren(...j.candles.map(candleEl)); count();
  } catch (e) { /* keep the wall that is already on the page */ }
}
function refreshText() {
  document.querySelectorAll(".mn[data-anon]").forEach((n) => (n.textContent = tx("anonymous")));
  btn.textContent = tx(lastBtn); setSt(curSt); count();
}
document.addEventListener("langchange", refreshText);
function done() {
  sec.classList.add("lit"); btn.removeAttribute("aria-busy"); lastBtn = "btn_lit"; btn.textContent = tx("btn_lit");
  setSt("st_done"); loadWall();
}
async function light() {
  if (busy || lit) return;
  busy = true; btn.disabled = true; btn.setAttribute("aria-busy", "true"); setSt("st_prep");
  try {
    const r = await fetch("/api/candles", { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify({ name: $("#nmIn").value.trim().slice(0, 50) }) });
    if (!r.ok) { const e = new Error("http"); e.code = r.status; throw e; }
    saved = await r.json();
  } catch (e) {
    busy = false; btn.disabled = false; btn.removeAttribute("aria-busy");
    setSt(e && e.code === 429 ? "st_rate" : "st_fail"); return;
  }
  setSt("st_match");
  if (RM) { lit = true; done(); run(); } else { cer = performance.now() / 1000; run(); }
}
btn.onclick = light;
btn.textContent = tx("btn_light"); setSt("st_idle"); count();
})();
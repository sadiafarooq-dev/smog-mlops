"use strict";
let lang="en";
try{lang=localStorage.getItem("lang")==="ur"?"ur":"en"}catch(e){}
const $=id=>document.getElementById(id);
const t=(k,v={})=>TEXT[lang][k].replace(/\{(\w+)\}/g,(m,n)=>v[n]??"");
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const COLORS=[["#00e400","#16262e"],["#ffff00","#16262e"],["#ff7e00","#16262e"],["#d90000","#fff"],["#8f3f97","#fff"],["#7e0023","#fff"]]; // official US AQI colours
const level=v=>[50,100,150,200,300].filter(x=>v>x).length;
const show500=v=>v>=500?"500+":v;                    // the official scale ends at 500
const cityName=c=>lang==="ur"?URDU[c]||c:c.split("_").map(w=>w[0].toUpperCase()+w.slice(1)).join(" ");
const PK=5*3600e3,HOUR=3600e3;                       // Pakistan is always UTC+5
const pkHour=x=>new Date(+new Date(x)+PK).getUTCHours();
function hour(x){
  const h=pkHour(x),h12=h%12||12;
  if(lang==="en")return `${h12} ${h<12?"am":"pm"}`;
  return `${h<4||h>=20?"رات":h<12?"صبح":h<16?"دوپہر":"شام"} ${h12} بجے`;
}
const day=x=>new Date(x).toLocaleDateString(lang==="ur"?"ur-PK-u-nu-latn":"en-GB",{timeZone:"Asia/Karachi",weekday:"long"});
const shortDay=x=>lang==="ur"?day(x):day(x).slice(0,3);
const ABOUT=["monitoring","sensors","lab"],PAGES=["cities",...ABOUT];   // the project pages are apart from the user pages
const cache={};
const load=p=>cache[p]??=fetch(p).then(r=>{if(!r.ok)throw Error(p+" "+r.status);return r.json()}).catch(e=>{delete cache[p];throw e});
let data,map,pins={},current,who=0,all=false,machine=0;

/* ---------- one chart function for every line chart ---------- */
function plot(box,o){
  const W=Math.max(300,box.clientWidth),H=o.h||(W<500?260:320),L=42,R=10,T=16,B=o.sub?44:40;
  const ys=o.series.flatMap(s=>s.pts.map(p=>p.y)).concat((o.band||[]).map(b=>b.hi)).filter(v=>v!=null);
  let top=o.top;if(!top){const m=Math.max(...ys);const st=m>250?100:m>100?50:m>40?20:m>12?5:m>5?2:1;o.step=o.step||st;top=Math.ceil((m*1.03)/o.step)*o.step}
  const x=v=>L+(v-o.x0)/(o.x1-o.x0)*(W-L-R),y=v=>T+(1-v/top)*(H-T-B);
  const path=pts=>{let d="",on=false;for(const p of pts){if(p.y==null){on=false;continue}d+=(on?"L":"M")+x(p.x).toFixed(1)+" "+y(Math.min(top,p.y)).toFixed(1);on=true}return d};
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(o.label)}" font-size="13" font-family="Familjen Grotesk, Noto Nastaliq Urdu, sans-serif">`;
  for(let v=0;v<=top+1e-9;v+=o.step)s+=`<line x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}" stroke="#c3ced3"/><text x="${L-7}" y="${y(v)+4}" text-anchor="end" fill="#4b5e67">${v}</text>`;
  for(const k of o.ticks){const px=Math.max(L+4,Math.min(W-24,x(k.x)));s+=`<text x="${px}" y="${H-B+18}" text-anchor="middle" fill="#4b5e67">${esc(k.text)}</text>`;if(k.sub)s+=`<text x="${px}" y="${H-B+36}" text-anchor="middle" fill="#16262e">${esc(k.sub)}</text>`}
  if(o.xname)s+=`<text x="${(L+W-R)/2}" y="${H-4}" text-anchor="middle" fill="#4b5e67">${esc(o.xname)}</text>`;
  if(o.band?.length)s+=`<path d="${path(o.band.map(b=>({x:b.x,y:b.hi})))}${path(o.band.map(b=>({x:b.x,y:b.lo})).reverse()).replace("M","L")}Z" fill="#1d5f8a" opacity=".18"/>`;
  for(const q of o.series){
    if(!q.dotsOnly)s+=`<path d="${path(q.pts)}" fill="none" stroke="${q.color}" stroke-width="2.5" stroke-linejoin="round" ${q.dash?'stroke-dasharray="6 5"':""}/>`;
    if(q.dots)for(const p of q.pts)if(p.y!=null&&p.x<=o.x1)s+=`<circle cx="${x(p.x)}" cy="${y(p.y)}" r="5" fill="${q.color}" stroke="#eef2f3" stroke-width="2"/>`;
  }
  if(o.mark)s+=`<line x1="${x(o.mark.x)}" x2="${x(o.mark.x)}" y1="${T}" y2="${H-B}" stroke="#16262e" stroke-dasharray="3 4"/><text x="${x(o.mark.x)-6}" y="${T+10}" text-anchor="end" fill="#16262e">${esc(o.mark.text)}</text>`;
  s+=`<line class="cur" y1="${T}" y2="${H-B}" stroke="#4b5e67" visibility="hidden"/></svg><div class="tip"></div>`;
  box.innerHTML=s;
  const svg=box.firstChild,cur=svg.querySelector(".cur"),tip=box.lastChild,xs=[...new Set(o.series.flatMap(q=>q.pts.filter(p=>p.y!=null).map(p=>p.x)))].filter(v=>v<=o.x1);
  svg.onpointermove=e=>{
    const r=svg.getBoundingClientRect(),v=o.x0+((e.clientX-r.left)*W/r.width-L)/(W-L-R)*(o.x1-o.x0);
    const best=xs.reduce((a,b)=>Math.abs(b-v)<Math.abs(a-v)?b:a);
    cur.setAttribute("x1",x(best));cur.setAttribute("x2",x(best));cur.setAttribute("visibility","visible");
    showTip(tip,o.tip(best),x(best)*r.width/W,r.width);
  };
  svg.onpointerleave=()=>{cur.setAttribute("visibility","hidden");tip.style.display="none"};
}
function showTip(tip,text,px,width,top=-24){
  tip.textContent=text;tip.dir=lang==="ur"?"rtl":"ltr";tip.style.display="block";
  tip.style.left=Math.max(0,Math.min(width-tip.offsetWidth,px-tip.offsetWidth/2))+"px";tip.style.top=top+"px";
}
function timeTicks(a,b,W){
  const every=(W<500||b-a>80*HOUR?24:12)*HOUR,out=[];
  for(let v=Math.ceil((a+PK)/every)*every-PK;v<=b;v+=every){
    const mid=pkHour(v)===0;
    out.push({x:v,text:lang==="ur"?(mid?"رات 12":"دن 12"):(mid?"12 am":"12 pm"),sub:mid?shortDay(v):""});
  }
  return out;
}

/* ---------- forecast page ---------- */
const real=c=>c.real&&c.real.source!=="none"?c.real:null;   // forecast from real sensors, when there is one
const main=c=>real(c)?real(c).aqi:c.tomorrow.aqi;           // the number we show first
const num500=v=>v>=500?'<bdi dir="ltr">500+</bdi>':v;
const errOf=(c,i)=>(c.forecast.error||[])[i]??c.model.typical_error;
function drawForecast(c){
  const past=c.past.times.map((x,i)=>({x:+new Date(x),y:c.past.aqi[i]})),fut=c.forecast.times.map((x,i)=>({x:+new Date(x),y:c.forecast.aqi[i]}));
  const last=past.at(-1),box=$("chart");
  plot(box,{x0:past[0].x,x1:fut.at(-1).x,sub:true,label:`${cityName(c.id)}: ${c.now.aqi}, ${c.tomorrow.aqi}`,
    series:[{pts:past,color:"#16262e"},{pts:[last,...fut],color:"#1d5f8a"}],
    band:fut.map((p,i)=>({x:p.x,lo:Math.max(0,p.y-errOf(c,i)),hi:Math.min(500,p.y+errOf(c,i))})),
    mark:{x:last.x,text:t("nowWord")},ticks:timeTicks(past[0].x,fut.at(-1).x,box.clientWidth),
    tip:v=>{const f=v>last.x,p=(f?fut:past).find(p=>p.x===v);return `${shortDay(v)} ${hour(v)}: ${p.y}${f?` (${t("forecastWord")})`:""}`}});
}
function drawWhy(c){
  const box=$("why");box.innerHTML="";
  if(!c.why){$("why-sub").textContent=t("whyNone");return}
  $("why-sub").textContent=t("whySub",{usual:c.why.usual,v:show500(c.tomorrow.aqi)});
  const list=c.why.reasons.filter(r=>Math.abs(r.effect)>=1).slice(0,7),most=Math.max(...list.map(r=>Math.abs(r.effect)),1);
  box.innerHTML=list.map(r=>{
    const w=Math.abs(r.effect)/most*32,up=r.effect>0,k="v_"+r.group;
    const small=r.value!=null&&TEXT.en[k]?`<small>${esc(t(k,r))}</small>`:"";
    return `<div class="reason"><div>${esc(t("g_"+r.group))}${small}</div><div class="bar"><i class="${up?"up":"down"}" style="width:${w}%;${up?"left:50%":"right:50%"}"></i><b style="${up?`left:calc(50% + ${w}% + 6px)`:`right:calc(50% + ${w}% + 6px)`}">${up?"+":"−"}${Math.abs(r.effect)}</b></div></div>`}).join("")+`<p class="note">${esc(t("whyNote"))}</p>`;
}
const bestTime=c=>{          // the two cleanest hours between 6 am and 10 pm
  const f=c.forecast.times.map((x,i)=>({x:+new Date(x),v:c.forecast.aqi[i]}));let best=null;
  for(let i=0;i+1<f.length;i++){const h=pkHour(f[i].x);if(h<6||h>20)continue;const v=(f[i].v+f[i+1].v)/2;if(!best||v<best.v)best={i,v,from:f[i].x,to:f[i].x+2*HOUR}}
  return best;
};
const ENDS=[0,50,100,150,200,300,500];
function drawScale(v){
  const l=level(v),at=Math.min(100,(l+(Math.min(v,500)-ENDS[l])/(ENDS[l+1]-ENDS[l]))/6*100);
  $("scale").innerHTML=`<b style="left:${at.toFixed(1)}%"></b><div>${COLORS.map(c=>`<i style="background:${c[0]}"></i>`).join("")}</div><p>${ENDS.map(e=>`<span>${e}</span>`).join("")}</p>`;
}
function drawTodo(c,l){
  const b=bestTime(c);$("todo").hidden=false;
  $("do-out").textContent=b?t(l>=4?"doOutBad":"doOutAt",{from:hour(b.from),to:hour(b.to)}):"";
  $("share").href="https://wa.me/?text="+encodeURIComponent(t("shareText",{city:cityName(c.id),v:show500(main(c)),level:lang==="en"?t("l"+l).toLowerCase():t("l"+l),from:b?hour(b.from):"",to:b?hour(b.to):""})+" "+location.origin+"/#"+c.id);
  for(const k of ["mask","kids","home"])$("do-"+k).textContent=t(k+l);
}
const QUICK=["karachi","lahore","faisalabad","islamabad","multan","peshawar","quetta","hyderabad"];
function drawQuick(){
  $("quick").innerHTML="";
  for(const id of QUICK){
    const c=data.cities.find(c=>c.id===id);if(!c)continue;
    const l=level(main(c)),b=document.createElement("button"),n=document.createElement("b"),s=document.createElement("span");
    b.type="button";b.dataset.id=id;n.innerHTML=num500(main(c));n.style.cssText=`background:${COLORS[l][0]};color:${COLORS[l][1]}`;s.textContent=cityName(id);
    b.title=t("l"+l);b.append(n,s);b.onclick=()=>{show(id);scrollTo({top:0,behavior:"smooth"})};$("quick").append(b);
  }
}
/* The position stays in the browser. It is never sent to us. */
const near=$("near");near.hidden=!navigator.geolocation||/ClearSkyApp/.test(navigator.userAgent);
near.onclick=()=>{
  const say=x=>$("near-text").textContent=x;if(!data)return;say(t("nearWait"));
  navigator.geolocation.getCurrentPosition(p=>{
    const R=Math.PI/180,{latitude:a,longitude:o}=p.coords;
    const km=c=>12742*Math.asin(Math.sqrt(Math.sin((c.lat-a)*R/2)**2+Math.cos(a*R)*Math.cos(c.lat*R)*Math.sin((c.lon-o)*R/2)**2));
    const c=data.cities.reduce((x,y)=>km(y)<km(x)?y:x);show(c.id);say(t("nearDone",{city:cityName(c.id),km:Math.round(km(c))}));
  },()=>say(t("nearNo")),{timeout:10000,maximumAge:600000});
};
function drawOut(c){
  $("who").innerHTML="";
  for(let i=0;i<5;i++){const b=document.createElement("button");b.type="button";b.textContent=t("p"+i);b.setAttribute("role","radio");b.setAttribute("aria-checked",i===who);b.onclick=()=>{who=i;drawOut(c);$("who").children[i].focus()};$("who").append(b)}
  const f=c.forecast.times.map((x,i)=>({x:+new Date(x),v:c.forecast.aqi[i]}));
  const best=bestTime(c);
  const lo=Math.min(...f.map(p=>p.v)),hi=Math.max(...f.map(p=>p.v)),shade=v=>real(c)?`hsl(203 42% ${Math.round(84-54*(v-lo)/Math.max(1,hi-lo))}%)`:COLORS[level(v)][0];   // darker = dirtier than the other hours
  $("strip").innerHTML=`<div class="cells">${f.map((p,i)=>`<i class="${best&&(i===best.i||i===best.i+1)?"best":""}" style="background:${shade(p.v)}" title="${esc(shortDay(p.x)+" "+hour(p.x)+": "+p.v)}"></i>`).join("")}</div><div class="hours">${f.map((p,i)=>`<span>${i%(innerWidth<=820?6:3)===0?esc(hour(p.x)):""}</span>`).join("")}</div>`;
  const out=$("out");out.innerHTML="";if(!best)return;
  const r=real(c),l=r?level(r.aqi):level(Math.round(best.v)),tip=who===0?[0,0,1,2,3,4][l]:[0,1,2,3,4,4][l];
  const add=(tag,x)=>{const e=document.createElement(tag);e.textContent=x;out.append(e)};
  add("strong",t("best",{from:hour(f[best.i].x),to:hour(f[best.i].x+2*HOUR)}));
  add("p",(r?t("bestReal"):t("bestAvg",{v:Math.round(best.v),level:lang==="en"?t("l"+l).toLowerCase():t("l"+l)}))+" "+t("o"+tip));
  if(who===2)add("p",t("asthma"));
  if((who===0||who===4)&&l>=2)add("p",t("mask"));
  const n=document.createElement("p");n.className="note";n.textContent=t("onlyDay");out.append(n);
}
const LABELS={karachi:"left",lahore:"right",islamabad:"right",peshawar:"left",quetta:"left",gwadar:"right"};
const NUDGE={gujrat:[-14,-6],sialkot:[8,-6],gujranwala:[-6,8],lahore:[8,4],abbottabad:[4,-6],islamabad:[6,10],mardan:[2,-6],peshawar:[-10,4],mingora:[0,-8],faisalabad:[-2,-2],okara:[6,6],sahiwal:[-6,8],jhang:[-6,0],larkana:[-8,-2],sukkur:[4,4]};
function drawMap(){
  if(!window.L){$("map").textContent=t("mapFail");return}
  if(map)map.remove();
  const small=innerWidth<=820,size=small?20:28;
  map=L.map("map",{scrollWheelZoom:false,maxZoom:8,zoomSnap:.25});
  L.tileLayer("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg",{maxZoom:8,attribution:'Imagery: <a href="https://earthdata.nasa.gov/gibs">NASA GIBS</a>'}).addTo(map);
  map.fitBounds(data.cities.map(c=>[c.lat,c.lon]),small?{paddingTopLeft:[24,24],paddingBottomRight:[76,24]}:{padding:[50,34]});
  pins={};
  for(const c of data.cities){
    const l=level(main(c)),e=document.createElement("div"),n=NUDGE[c.id]||[0,0],k=small?.6:1;
    if(!small)e.innerHTML=num500(main(c));
    if(LABELS[c.id]&&!(small&&c.id==="gwadar")){const s=document.createElement("span");s.className="nm"+(LABELS[c.id]==="left"?" left":"");s.textContent=cityName(c.id);if(small){s.style.top="-1px";s.style[LABELS[c.id]==="left"?"insetInlineEnd":"insetInlineStart"]="24px"}e.append(s)}
    const m=L.marker([c.lat,c.lon],{title:`${cityName(c.id)}: ${show500(main(c))}, ${t("l"+l)}`,alt:cityName(c.id),icon:L.divIcon({className:"pin",html:e,iconSize:[size,size],iconAnchor:[size/2-n[0]*k,size/2-n[1]*k]})}).addTo(map);
    m.getElement().style.background=COLORS[l][0];m.getElement().style.color=COLORS[l][1];
    const wd=real(c)?.wind;if(wd&&wd.speed>=2){const a=document.createElement("i");a.className="arrow";a.style.transform=`rotate(${wd.from+180}deg) translateY(-${size/2+7}px)`;m.getElement().append(a)}   // points where the wind blows to
    m.on("click",()=>{location.hash=c.id});pins[c.id]=m;
  }
}
function drawTable(){
  const rows=[...data.cities].sort((a,b)=>main(b)-main(a)),body=$("rows");body.innerHTML="";
  const td=(r,x)=>{const e=document.createElement("td");if(x!=null)e.textContent=x;r.append(e);return e};
  for(const c of all?rows:rows.slice(0,10)){
    const r=document.createElement("tr"),b=document.createElement("button"),l=level(main(c)),d=document.createElement("span"),v=document.createElement("span");
    r.dataset.id=c.id;b.type="button";b.textContent=cityName(c.id);b.onclick=()=>{location.hash=c.id};
    td(r).append(b);d.className="dot";d.style.background=COLORS[l][0];
    v.innerHTML=num500(main(c));td(r).append(d,v,lang==="en"?", "+t("l"+l).toLowerCase():"، "+t("l"+l));
    td(r,t("a"+l));
    r.classList.toggle("on",c.id===current);body.append(r);
  }
  $("more").textContent=all?t("showLess"):t("showAll",{n:rows.length});$("more").hidden=rows.length<=10;
}
function source(c){
  const r=real(c);
  return r.source==="own"?t(r.sensors===1?"src1":r.sensors?"srcOwn":"srcOwnFew",{n:r.sensors}):t("srcNear",{city:cityName(r.nearest),km:r.km});
}
/* ---------- smog alerts on this phone ---------- */
let bellCity="",bellSay="";
const settings=async v=>{const c=await caches.open("settings");if(v!==undefined)return c.put("/alert-settings",new Response(JSON.stringify(v)));const r=await c.match("/alert-settings");return r?r.json():null};
const post=(url,v)=>fetch(url,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(v)});
function drawBell(id,mine){
  $("bell").hidden=false;bellCity=id;
  const on=$("bell-on");on.hidden=mine===id;on.textContent=t(mine?"aMove":"aOn",{city:cityName(id)});
  $("bell-off").hidden=!mine;$("bell-text").textContent=bellSay||(mine?t("aIsOn",{city:cityName(mine)}):"");
}
async function bell(id){
  if(/ClearSkyApp/.test(navigator.userAgent))return;   // web alerts do not work inside the Android app
  if(!("serviceWorker" in navigator)||!("caches" in window))return;
  if(!("PushManager" in window)){   // iPhones allow it only for a website on the Home Screen
    if(/iPhone|iPad/.test(navigator.userAgent)){$("bell").hidden=false;$("bell-on").hidden=true;$("bell-text").textContent=t("aApple")}
    return;
  }
  const reg=await navigator.serviceWorker.getRegistration(),sub=reg&&await reg.pushManager.getSubscription(),s=await settings();
  drawBell(id,sub&&s?s.city:"");
}
async function bellOn(){
  const id=bellCity,b=$("bell-on");b.disabled=true;bellSay=t("aWait");$("bell-text").textContent=bellSay;
  try{
    if(await Notification.requestPermission()!=="granted")throw "aDenied";
    await navigator.serviceWorker.register("/sw.js");
    const reg=await navigator.serviceWorker.ready,{key}=await (await fetch("/api/push/key")).json();
    const raw=Uint8Array.from(atob(key.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0));
    const sub=await reg.pushManager.getSubscription()||await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:raw});
    await settings({city:id,lang});
    if(!(await post("/api/push/on",{endpoint:sub.endpoint,city:id,lang})).ok){await sub.unsubscribe();throw "aFailed"}
    bellSay=t("aDone",{city:cityName(id)});
  }catch(e){console.warn(e);bellSay=t(typeof e==="string"?e:"aFailed")}
  b.disabled=false;await bell(id);bellSay="";
}
async function bellOff(){
  const reg=await navigator.serviceWorker.getRegistration(),sub=reg&&await reg.pushManager.getSubscription();
  if(sub){await post("/api/push/off",{endpoint:sub.endpoint}).catch(()=>{});await sub.unsubscribe()}
  bellSay=t("aStopped");await bell(bellCity);bellSay="";
}
$("bell-on").onclick=bellOn;$("bell-off").onclick=bellOff;

function windText(w){
  const way=t("w"+Math.round(w.from/45)%8);
  return w.speed<2?t("windCalm"):w.city?t("windFrom",{way,city:cityName(w.city),s:Math.round(w.speed)}):t("windOnly",{way,s:Math.round(w.speed)});
}
function show(id){
  const c=data.cities.find(c=>c.id===id)||[...data.cities].sort((a,b)=>main(b)-main(a))[0],R=real(c),l=level(main(c)),pl=level(c.peak.aqi);
  if(current!==c.id)$("near-text").textContent="";current=c.id;$("city").value=c.id;$("othername").textContent=lang==="en"?URDU[c.id]:c.name;$("othername").lang=lang==="en"?"ur":"en";
  $("aqi").innerHTML=num500(main(c));$("chart-real").hidden=!R;$("tag").textContent=t("l"+l);$("tag").style.cssText=`background:${COLORS[l][0]};color:${COLORS[l][1]}`;
  $("when").textContent=R?t("realWhen",{day:day(R.time),hour:hour(R.time)}):t("expected",{day:day(c.tomorrow.time),hour:hour(c.tomorrow.time),now:show500(c.now.aqi)});
  bell(c.id).catch(e=>console.warn(e));
  const before=R?R.today:c.now.aqi,after=R?R.pm:c.tomorrow.aqi,k=R?0:1;
  $("trend").textContent=before?t((after<before*.9?"better":after>before*1.1?"worse":"same")+k):"";
  drawScale(main(c));drawTodo(c,l);
  document.querySelectorAll("#quick button").forEach(b=>b.classList.toggle("on",b.dataset.id===c.id));
  $("real").textContent=R?t("realPm",R)+" "+(R.today!=null?t("realToday",R)+" ":"")+source(c)+"."+(R.wind?" "+windText(R.wind):""):data.real?t("realNone"):"";$("dust").hidden=!c.dust;$("dust").textContent=t("dust");$("advice").textContent=t("a"+l);
  const w=$("worst");w.hidden=!!R||pl<=l;   // with real sensors, the average already leads
  if(!R&&pl>l){w.textContent=t("worse",{v:show500(c.peak.aqi),level:lang==="en"?t("l"+pl).toLowerCase():t("l"+pl),day:day(c.peak.time),hour:hour(c.peak.time),advice:t("a"+pl)});w.style.background=COLORS[pl][0];w.style.color=COLORS[pl][1]}
  $("haze").setAttribute("opacity",Math.min(.93,Math.max(0,(main(c)-30)/300)).toFixed(2));
  $("chart-title").textContent=t("chartTitle",{city:cityName(c.id)});
  drawDetails();drawOut(c);
  document.querySelectorAll("#rows tr").forEach(r=>r.classList.toggle("on",r.dataset.id===c.id));
  for(const k in pins){pins[k].getElement()?.classList.toggle("on",k===c.id);pins[k].setZIndexOffset(k===c.id?1000:0)}
  if(!PAGES.includes(location.hash.slice(1)))try{history.replaceState(null,"","#"+c.id)}catch(e){}
}
function forecastPage(){
  return load("/api/forecast").then(d=>{
    data=d;$("content").hidden=false;$("error").hidden=true;$("scene").hidden=false;
    const mins=Math.round((Date.now()-new Date(d.generated_at))/6e4),up=$("updated");
    up.textContent=mins<2?t("justNow"):mins<120?t("minsAgo",{n:mins}):t("hoursAgo",{n:Math.round(mins/60)});
    up.classList.toggle("old",mins>180);if(mins>180)up.textContent+=" "+t("delayed");
    const s=$("city");s.innerHTML="";s.setAttribute("aria-label",t("choose"));
    for(const c of [...d.cities].sort((a,b)=>cityName(a.id).localeCompare(cityName(b.id),lang))){const o=document.createElement("option");o.value=c.id;o.textContent=cityName(c.id);s.append(o)}
    s.onchange=()=>show(s.value);
    const T=d.telegram;$("alerts").hidden=!T;if(T){$("alerts-link").href="https://t.me/"+encodeURIComponent(T.channel);$("bot-link").href="https://t.me/"+encodeURIComponent(T.bot)}
    drawQuick();const h=location.hash.slice(1);show(PAGES.includes(h)||!h?current||"lahore":h);
  }).catch(e=>{console.error(e);if(!data){$("scene").hidden=true;$("content").hidden=true;$("error").hidden=false}});
}
/* The graph and the reasons are drawn only when somebody opens them. */
function drawDetails(){const c=data&&data.cities.find(c=>c.id===current);if(c&&$("details").open){drawForecast(c);drawWhy(c)}}
$("details").ontoggle=drawDetails;
async function citiesPage(){
  try{data=await load("/api/forecast")}catch(e){$("map-title").textContent=t("errTitle");$("map").textContent=t("errText");return}
  $("map-title").textContent=t("mapTitle",{n:data.cities.length});drawMap();drawTable();
}
$("more").onclick=()=>{all=!all;drawTable()};

/* ---------- monitoring page ---------- */
const section=(html,cls="")=>`<section class="${cls}">${html}</section>`;
const failed=box=>{box.innerHTML=section(`<h2 class="top">${esc(t("errTitle"))}</h2><p>${esc(t("errText"))}</p>`)};
let mCity;
/* The six steps of the MLOps system, with values from right now. */
async function pipeline(){
  const get=p=>load(p).catch(()=>null),[f,lab,m]=await Promise.all([get("/api/forecast"),get("/api/lab"),get("/api/monitoring")]);
  const r=f&&f.real,T=lab&&lab.timeline,mins=f?Math.max(0,Math.round((Date.now()-new Date(f.generated_at))/6e4)):null,checks=m?m.checks_24+m.checks_6:0;
  const at=x=>({day:day(x),hour:hour(x)}),steps=[];
  steps.push(r?[1,t("st1",{n:r.sensors}),t("p1t",at(r.time))]:[0,t("p1no"),t("p1not")]);
  steps.push(T?[Date.now()/1000-T.started_at<48*3600,t("st2",{n:T.machines.reduce((a,x)=>a+x.tasks.length,0),s:Math.round(Math.max(...T.machines.flatMap(x=>Object.values(x.phases).map(p=>p.ended))))}),t("p2t",{m:T.machines.length,...at(T.started_at*1000)})]:[0,t("p2no"),""]);
  steps.push(r?[1,t("st3"),t("p3t",{v:r.version})]:[0,t("p3no"),""]);
  steps.push(f?[mins<=180,t("st4",{c:f.cities.length}),t("p4t",{n:mins})]:[0,t("errTitle"),""]);
  steps.push(checks?[!m.warnings.length,t("st5",{n:checks.toLocaleString("en")}),t("p5t",{w:m.warnings.length})]:[1,t("p5no"),t("mWaitText")]);
  steps.push([1,t(r&&r.rolled_back?"p6on":"st6"),t("p6t")]);
  const bad=steps.filter(s=>!s[0]).length;
  return section(`<h2 class="top">${esc(t("pTitle"))}</h2><p class="lead">${esc(t("pSub"))}</p><div class="status ${bad?"warning":"good"}">${esc(bad?t("pBad",{n:bad}):t("pOk"))}</div><ol class="pipe">${steps.map((s,i)=>`<li class="${s[0]?"":"bad"}"><span>${i+1}. ${esc(t(`p${i+1}n`))}</span><strong>${esc(s[1])}</strong><p>${esc(s[2])}</p></li>`).join("")}</ol><p class="note"><a href="https://github.com/sadiafarooq-dev/smog-mlops" target="_blank" rel="noopener">${esc(t("code"))}</a></p>`);
}
async function monitoringPage(){
  const box=$("monitoring"),pipe=await pipeline();let d;
  try{d=await load("/api/monitoring")}catch(e){box.innerHTML=pipe+section(`<h2>${esc(t("mTitle"))}</h2><p class="lead">${esc(t("mSub"))}</p><div class="status"><strong>${esc(t("mWait"))}</strong><p>${esc(t("mWaitText"))}</p></div>`);return}
  const num=(v,k)=>`<div><b>${v==null?"–":v}</b>${esc(t(k))}</div>`,judged=d.cities.some(c=>c.status!=="collecting");
  const none=!d.checks_24&&!d.checks_6;
  const state=none?["","<strong>"+esc(t("mWait"))+"</strong><p>"+esc(t("mWaitText"))+"</p>"]:d.warnings.length?["warning",esc(t("mWarn",{list:d.warnings.map(cityName).join(lang==="ur"?"، ":", ")}))]:judged?["good",esc(t("mGood"))]:["",esc(t("mEarly",{n:d.enough}))];
  const unusual=d.cities.filter(c=>c.unusual.length);
  let h=pipe+section(`<h2>${esc(t("mTitle"))}</h2><p class="lead">${esc(t("mSub"))}</p>${none?"":`<div class="numbers">${num(d.error_24,"m24")}${num(d.error_guess,"mg")}${num(d.tested,"mt")}${num(d.error_6,"m6")}</div>`}<div class="status ${state[0]}">${state[1]}</div>${none?"":`<p class="note">${esc(t("mCount",{n:d.checks_24+d.checks_6}))}</p>`}`);
  if(!none){
    const withData=d.cities.filter(c=>c.recent.length);
    if(!withData.some(c=>c.id===mCity))mCity=(withData.find(c=>c.id===current)||withData[0]).id;
    h+=section(`<h2 id="m-title"></h2><p class="sub" id="m-sub"></p><p style="margin-top:10px"><select class="picker" id="m-city" aria-label="${esc(t("choose"))}">${withData.map(c=>`<option value="${c.id}" ${c.id===mCity?"selected":""}>${esc(cityName(c.id))}</option>`).join("")}</select></p><div id="m-chart" class="chart"></div><div class="key"><span><i></i>${esc(t("mActual"))}</span><span><i class="f"></i><b id="m-key"></b></span></div>`);
    const order={warning:0,good:1,collecting:2};
    h+=section(`<h2>${esc(t("mTable"))}</h2><p class="sub">${esc(t("mRule",{x:d.too_high}))}</p><div class="scroll"><table><thead><tr>${["city","mStatus","mHours","m24","mg","mt"].map(k=>`<th>${esc(t(k))}</th>`).join("")}</tr></thead><tbody>${[...d.cities].sort((a,b)=>order[a.status]-order[b.status]||(b.error_24||0)-(a.error_24||0)).map(c=>`<tr><td><strong>${esc(cityName(c.id))}</strong></td><td>${esc(t("s_"+c.status))}</td><td>${c.hours}</td><td>${c.error_24??"–"}</td><td>${c.error_guess??"–"}</td><td>${c.tested}</td></tr>`).join("")}</tbody></table></div>`);
  }
  h+=section(`<h2>${esc(t("mUnusual"))}</h2><p class="sub">${esc(t(unusual.length?"mUnusualSub":"mUnusualNone"))}</p>${unusual.length?`<div class="scroll"><table><tbody>${unusual.flatMap(c=>c.unusual.map(u=>[c,u])).slice(0,15).map(([c,u])=>`<tr><td><strong>${esc(cityName(c.id))}</strong></td><td>${esc(t("i_"+u.input))}</td><td>${esc(t("range",u))}</td></tr>`).join("")}</tbody></table></div>`:""}`);
  box.innerHTML=h;
  if(!none){const draw=()=>{
    const c=d.cities.find(c=>c.id===mCity),use24=c.recent.some(r=>r[2]!=null),k=use24?2:3,p=c.recent.map(r=>({x:+new Date(r[0]),a:r[1],f:r[k]})),b=$("m-chart");
    $("m-title").textContent=t("mChart",{city:cityName(c.id)});$("m-key").textContent=t(use24?"mSaid":"mSaid6");$("m-sub").textContent=use24?t("mChartSub"):"";
    if(p.length<2){b.textContent=t("mNoChart");return}
    plot(b,{x0:p[0].x,x1:p.at(-1).x,sub:true,label:t("mChart",{city:cityName(c.id)}),series:[{pts:p.map(q=>({x:q.x,y:q.a})),color:"#16262e",dots:p.length<13},{pts:p.map(q=>({x:q.x,y:q.f})),color:"#1d5f8a",dots:p.length<13}],ticks:p.at(-1).x-p[0].x<12*HOUR?[p[0],p.at(-1)].map(q=>({x:q.x,text:hour(q.x)})):timeTicks(p[0].x,p.at(-1).x,b.clientWidth),
      tip:v=>{const q=p.find(q=>q.x===v);return `${shortDay(v)} ${hour(v)}: ${q.a} / ${q.f??"–"}`}});
  };$("m-city").onchange=e=>{mCity=e.target.value;draw()};draw()}
}

/* ---------- real sensors page ---------- */
const bars=(rows,unit="",digits=1)=>{const top=Math.max(...rows.map(r=>r[1]),.01);return `<div class="bars">${rows.map(([n,v,on])=>`<div class="${on?"on":""}"><span>${esc(n)}</span><i style="width:${Math.max(0,v/top*100).toFixed(1)}%"></i><b>${unit?v+unit:v.toFixed(digits)}</b></div>`).join("")}</div>`};
function windSection(w){
  const head=`<h2>${esc(t("wTitle"))}</h2><p class="lead">${esc(t("wSub"))}</p>`;
  if(!w)return section(head+`<div class="status">${esc(t("wNone"))}</div>`);
  const p=w.pairs,f=w.forecast,range=r=>t("wRange",{a:r[0],b:r[1]});
  return section(head+`<div class="status ${p.travels?"good":""}">${esc(t(p.travels?"wYes":"wNo"))}</div>
  <div class="pair"><div><h3>${esc(t("wPairs"))}</h3><p class="sub">${esc(t("wPairsSub",{n:p.pairs}))}</p>${bars([[t("wUp"),p.upwind.follows_percent,1],[t("wDown"),p.downwind.follows_percent]],"%")}<p class="note">${esc(t("wDiff"))} ${esc(range(p.difference_range))}</p></div>
  <div><h3>${esc(t("wModel"))}</h3><p class="sub">${esc(t("eErr"))}</p>${bars([[t("wWith"),f.error.upwind,1],[t("wWithout"),f.error.without],[t("wControl"),f.error.downwind]],"",2)}<p class="note">${esc(t(f.helps?"wHelps":"wNoHelp",{p:f.better_percent}))} ${esc(range(f.better_range))}</p></div></div><p class="note">${esc(t("wHow"))}</p>`);
}
async function sensorsPage(){
  const box=$("sensors");let e,live=null;
  try{e=await load("/api/evidence")}catch(x){return failed(box)}
  try{live=(await load("/api/forecast")).real}catch(x){}
  const o=e.own,h=e.hidden,less=(a,b)=>Math.round(100*(1-a/b)),wins=o.cities.filter(c=>c.said<c.today).length;
  const date=x=>new Date(x+":00:00Z").toLocaleDateString(lang==="ur"?"ur-PK-u-nu-latn":"en-GB",{month:"long",year:"numeric",timeZone:"UTC"});
  let s=section(`<h2 class="top">${esc(t("eTitle"))}</h2><p class="lead">${esc(t("eSub"))}</p><div class="numbers"><div><b>${less(o.error.said,o.error.satellite)}%</b>${esc(t("eLessSat"))}</div><div><b>${less(o.error.said,o.error.today)}%</b>${esc(t("eLessToday"))}</div><div><b>${wins} / ${o.cities.length}</b>${esc(t("eWins"))}</div><div><b>${o.range.inside_percent}%</b>${esc(t("eInside"))}</div></div><p class="note">${esc(t("eHow",{n:o.forecasts.toLocaleString("en"),from:date(o.from),to:date(o.to)}))}</p>`);
  s+=section(`<div class="pair"><div><h3>${esc(t("eOwn"))}</h3><p class="sub">${esc(t("eErr"))}</p>${bars([[t("eOurs"),o.error.said,1],[t("eToday"),o.error.today],[t("eNear"),o.error.nearby],[t("eSat"),o.error.satellite]])}</div><div><h3>${esc(t("eHid"))}</h3><p class="sub">${esc(t("eHidSub"))}</p>${bars([[t("eOurs"),h.error.said,1],[t("eNear"),h.error.nearby],[t("eSat"),h.error.satellite]])}</div></div>`);
  s+=section(`<h2>${esc(t("eSmog"))}</h2><p class="sub">${esc(t("eSmogSub"))}</p>${bars([[t("eOurs"),o.smog.said.caught,1],[t("eToday"),o.smog.today.caught],[t("eSat"),o.smog.satellite.caught]],"%")}<p class="note">${esc(t("eFalse",{a:o.smog.said.false_alarms,b:o.smog.today.false_alarms,c:o.smog.satellite.false_alarms}))}</p>`);
  s+=windSection(e.wind);
  const L=live&&live.score;
  s+=section(`<h2>${esc(t("eLive"))}</h2><p class="sub">${esc(t("eLiveSub"))}</p>${L&&L.checked?`<div class="numbers"><div><b>${L.checked}</b>${esc(t("eChecked"))}</div><div><b>${L.error}</b>${esc(t("eLiveErr"))}</div><div><b>${L.same}</b>${esc(t("eLiveSame"))}</div><div><b>${L.inside_percent}%</b>${esc(t("eInside"))}</div></div>`:`<div class="status">${esc(t("eLiveWait"))}</div>`}${live?`<p class="note">${esc(t(live.rolled_back?"eRolled":"eVersion",{v:live.version,n:live.sensors}))}</p>`:""}`);
  s+=section(`<h2>${esc(t("eCities"))}</h2><div class="scroll"><table><thead><tr>${["city","eN","eOurs","eToday","eSat"].map(k=>`<th>${esc(t(k))}</th>`).join("")}</tr></thead><tbody>${[...o.cities].sort((a,b)=>b.forecasts-a.forecasts).map(c=>`<tr><td><strong>${esc(cityName(c.id))}</strong></td><td>${c.forecasts}</td><td>${c.said.toFixed(1)}</td><td>${c.today.toFixed(1)}</td><td>${c.satellite.toFixed(1)}</td></tr>`).join("")}</tbody></table></div><p class="note">${esc(t("eLimits"))}</p><p class="note">${esc(t("eCredit"))} ${esc(t("foot"))}</p>`);
  box.innerHTML=s;
}

/* ---------- parallel lab ---------- */
let crashMode="queue_crash";
function drawCrash(C){
  const m=C.modes[crashMode],end=Math.max(...m.timeline.map(x=>x[4]),m.crash?m.crash.at:0),rows=[];
  for(let a=0;a<C.machines;a++)for(let w=0;w<C.workers;w++){
    const dead=m.crash&&m.crash.machine===a;
    const blocks=m.timeline.filter(x=>x[0]===a&&x[1]===w).map(x=>({a:x[3],b:x[4],color:x[5]?"#f2a600":"#1d5f8a",tip:`${x[2].split("|").slice(0,-1).map(p=>p==="own"?t("cOwn"):p==="hidden"?t("cHidden"):cityName(p)).join(", ")}: ${(x[4]-x[3]).toFixed(1)} s${x[5]?" ("+t("cSaved")+")":""}`}));
    if(dead){for(const x of m.crash.blocks)if(x[1]===w)blocks.push({a:x[3],b:m.crash.at,color:"#d90000",tip:t("cLost")});blocks.push({a:m.crash.at,b:end,color:"#d5dcdf",tip:t("cDead")})}
    rows.push({name:w?"":t("machine",{n:a+1}),blocks});
  }
  gantt($("c-chart"),rows,end,{rh:18,gap:2,label:t("cTitle")});
  document.querySelectorAll("#c-modes button").forEach(b=>b.setAttribute("aria-checked",b.dataset.m===crashMode));
}
function crashSection(C){
  if(!C)return section(`<h2>${esc(t("cTitle"))}</h2><p class="lead">${esc(t("cSub",{n:5}))}</p><div class="status">${esc(t("cNone"))}</div>`);
  const q=C.modes.queue_crash,f=C.modes.fixed_crash,names=Object.keys(C.modes);
  return section(`<h2>${esc(t("cTitle"))}</h2><p class="lead">${esc(t("cSub",{n:C.machines}))}</p><div class="numbers"><div><b>${q.finished} / ${C.tasks}</b>${esc(t("cQueueDone"))}</div><div><b>${f.finished} / ${C.tasks}</b>${esc(t("cFixedDone"))}</div><div><b dir="auto">${esc(t("sec",{n:q.noticed_after??"–"}))}</b>${esc(t("cNoticed"))}</div><div><b dir="auto">${esc(t("sec",{n:q.recovered_after??"–"}))}</b>${esc(t("cRecovered"))}</div></div>
  ${C.answers?`<div class="status ${C.answers.same_cpu_equal===C.answers.same_cpu?"good":"warning"}">${esc(t("cSame",{a:C.answers.same_cpu_equal,b:C.answers.same_cpu}))} ${esc(t(C.answers.changed?"cCpu":"cAll",{n:C.answers.forecasts.toLocaleString("en"),d:C.answers.average,m:C.answers.largest}))}</div>`:""}
  <div id="c-modes" class="choices" role="radiogroup">${names.map(n=>`<button type="button" role="radio" data-m="${n}">${esc(t("c_"+n))}</button>`).join("")}</div><div id="c-chart" class="chart"></div>
  <div class="key"><span><i class="sq" style="background:#1d5f8a"></i>${esc(t("cTask"))}</span><span><i class="sq" style="background:#d90000"></i>${esc(t("cLost"))}</span><span><i class="sq" style="background:#f2a600"></i>${esc(t("cSaved"))}</span><span><i class="sq" style="background:#d5dcdf"></i>${esc(t("cDead"))}</span></div>
  <div class="scroll"><table><thead><tr>${["cWay","cTime","cFinished","cWaiting"].map(k=>`<th>${esc(t(k))}</th>`).join("")}</tr></thead><tbody>${names.map(n=>`<tr><td><strong>${esc(t("c_"+n))}</strong></td><td>${esc(t("sec",{n:C.modes[n].seconds}))}</td><td>${C.modes[n].finished} / ${C.tasks}</td><td>${esc(t("sec",{n:C.modes[n].waiting}))}</td></tr>`).join("")}</tbody></table></div><p class="note">${esc(t("cNote",{t:C.trials,w:C.workers}))}</p>`);
}
const FAMILY={forest:"#257de0",neuralnet:"#f47230",boosting:"#00b894",extratrees:"#f2a600",ridge:"#ee7fac"};
const family=m=>m.split("_")[0];
function gantt(box,rows,x1,o){
  const W=Math.max(320,box.clientWidth),L=W<500?78:100,R=12,rh=o.rh,T=4,H=T+rows.length*rh+28,x=v=>L+v/x1*(W-L-R);
  let s=`<svg viewBox="0 0 ${W} ${H}" ${o.pick?'role="group"':'role="img"'} aria-label="${esc(o.label)}" font-size="13" font-family="Familjen Grotesk, Noto Nastaliq Urdu, sans-serif">`;
  const step=[1,2,5,10,20,30,60,120,300].find(v=>x1/v<=(W<500?4:8))||600;
  for(let v=0;v<=x1;v+=step)s+=`<line x1="${x(v)}" x2="${x(v)}" y1="${T}" y2="${H-24}" stroke="#c3ced3"/><text x="${x(v)}" y="${H-7}" text-anchor="middle" fill="#4b5e67">${v} s</text>`;
  rows.forEach((r,i)=>{
    const y=T+i*rh;s+=`<g ${o.pick?`class="lane" tabindex="0" role="button" aria-pressed="${r.on}" data-i="${r.id}"`:""}><rect x="0" y="${y}" width="${W}" height="${rh}" fill="${r.on?"#d3e0e5":"transparent"}"/><text x="4" y="${y+rh/2+4}" fill="#16262e" ${r.on?'font-weight="700"':""}>${esc(r.name)}</text>`;
    r.blocks.forEach((b,j)=>{const w=Math.max(1.5,x(b.b)-x(b.a)-1);s+=`<rect data-r="${i}" data-b="${j}" x="${x(b.a)}" y="${y+(o.gap||4)}" width="${w}" height="${rh-2*(o.gap||4)}" rx="${o.gap?1:2}" fill="${b.color}"/>`;if(b.text&&w>b.text.length*7+8)s+=`<text x="${x(b.a)+6}" y="${y+rh/2+4}" fill="#fff" pointer-events="none">${esc(b.text)}</text>`});
    s+="</g>";
  });
  box.innerHTML=s+`</svg><div class="tip"></div>`;
  const svg=box.firstChild,tip=box.lastChild;
  svg.onpointermove=e=>{const g=e.target.dataset;if(g.b==null){tip.style.display="none";return}const r=svg.getBoundingClientRect();showTip(tip,rows[g.r].blocks[g.b].tip,e.clientX-r.left,r.width,e.clientY-r.top-40)};
  svg.onpointerleave=()=>tip.style.display="none";
  if(o.pick)svg.querySelectorAll(".lane").forEach(g=>{const go=()=>o.pick(+g.dataset.i);g.onclick=go;g.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();go()}}});
}
async function labPage(){
  const box=$("lab");let d;
  try{d=await load("/api/lab")}catch(e){return failed(box)}
  const T=d.timeline,S=d.speedtests,secs=v=>v<120?t("sec",{n:Math.round(v)}):t("min",{n:(v/60).toFixed(1)});
  let h="",end=0;
  if(T){
    const tasks=T.machines.flatMap(m=>m.tasks);
    end=Math.max(...T.machines.flatMap(m=>Object.values(m.phases).map(p=>p.ended)));
    const start=Math.min(...tasks.map(x=>x[3])),busy=tasks.reduce((a,x)=>a+x[4]-x[3],0);
    let most=0,n=0;for(const [,v] of tasks.flatMap(x=>[[x[3],1],[x[4],-1]]).sort((a,b)=>a[0]-b[0]||a[1]-b[1])){n+=v;most=Math.max(most,n)}
    h+=section(`<h2 class="top">${esc(t("lTitle"))}</h2><p class="lead">${esc(t("lSub",{day:day(T.started_at*1000),hour:hour(T.started_at*1000),n:T.machines.length,c:T.machines.reduce((a,m)=>a+m.cities.length,0)}))}</p><div class="numbers"><div><b dir="auto">${esc(secs(end))}</b>${esc(t("lWall"))}</div><div><b dir="auto">${esc(secs(busy))}</b>${esc(t("lBusy"))}</div><div><b>${most}</b>${esc(t("lPar"))}</div></div>`);
    h+=section(`<h2>${esc(t("lAll"))}</h2><p class="sub">${esc(t("lAllSub"))}</p><div id="g-all" class="chart"></div><div class="key"><span><i class="sq" style="background:#8fa3ac"></i>${esc(t("lDown"))}</span><span><i class="sq" style="background:#1d5f8a"></i>${esc(t("lTrain"))}</span></div>`);
    h+=section(`<h2 id="one-title"></h2><p class="sub">${esc(t("lOneSub"))}</p><div id="g-one"></div><div class="key">${Object.entries(FAMILY).map(([k,c])=>`<span><i class="sq" style="background:${c}"></i>${esc(t("f_"+k))}</span>`).join("")}</div>`);
  }else h+=section(`<h2 class="top">${esc(t("lTitle"))}</h2><div class="status">${esc(t("lNone"))}</div>`);
  const tr=Math.min(...S.machines.map(m=>m.trials||1));
  h+=section(`<h2>${esc(t("lSpeed"))}</h2><p class="sub">${esc(t("lSpeedSub",{date:S.measured,c:S.cities,t:tr>1?t("tn",{n:tr}):t("t1")}))}</p><div class="pair"><div><h3>${esc(t("lMach"))}</h3><div id="s-mach" class="chart"></div><div class="key"><span><i style="border-color:#7d8f97;border-top-style:dashed"></i>${esc(t("ideal"))}</span><span><i style="border-color:#257de0"></i>${esc(t("measured"))}</span><span><i style="border-color:#b5532a"></i>${esc(t("withSetup"))}</span></div></div><div><h3>${esc(t("lWork"))}</h3><div id="s-work" class="chart"></div><div class="key"><span><i style="border-color:#7d8f97;border-top-style:dashed"></i>${esc(t("ideal"))}</span><span><i style="border-color:#257de0"></i>${esc(t("measured"))}</span></div></div></div>`);
  h+=crashSection(d.crash);
  h+=section(`<h2>${esc(t("aTitle"))}</h2><p class="lead">${esc(t("aSub"))}</p><div class="sliders"><label>${esc(t("aSerial"))}: <output id="o-s"></output><input id="r-s" type="range" min="0" max="50" step="1" value="10"></label><label>${esc(t("aN"))}: <output id="o-n"></output><input id="r-n" type="range" min="1" max="100" step="1" value="10"></label></div><p class="big-out" id="a-out" aria-live="polite"></p><div id="a-chart" class="chart"></div><div class="key"><span><i style="border-color:#1d5f8a"></i>${esc(t("aLaw"))}</span><span><i class="sq" style="background:#f47230;border-radius:50%"></i>${esc(t("measured"))}</span></div><p class="note" dir="auto">${esc(t("aFormula"))}</p>`);
  box.innerHTML=h;
  if(T){
    const drawOne=()=>{
      const m=T.machines.find(m=>m.machine===machine)||T.machines[0];machine=m.machine;
      $("one-title").textContent=t("lOne",{n:m.machine+1});const holder=$("g-one");holder.innerHTML="";
      for(const c of m.cities){                      // one small timeline for every city on this machine
        const mine=m.tasks.filter(x=>x[0]===c);if(!mine.length)continue;
        const z=Math.min(...mine.map(x=>x[3])),len=Math.max(...mine.map(x=>x[4]))-z,title=document.createElement("h3"),g=document.createElement("div");
        title.textContent=cityName(c);title.style.marginTop="18px";g.className="chart";holder.append(title,g);
        const W=[...new Set(mine.map(x=>x[1]))].sort();
        gantt(g,W.map(w=>({name:t("worker",{n:w+1}),blocks:mine.filter(x=>x[1]===w).map(x=>({a:x[3]-z,b:x[4]-z,color:FAMILY[family(x[2])],tip:`${t("f_"+family(x[2]))}, ${x[2].split("_").slice(1).join(" ")}: ${(x[4]-x[3]).toFixed(2)} s`}))})),len,{rh:30,label:cityName(c)});
      }
    };
    const drawAll=()=>gantt($("g-all"),T.machines.map(m=>({id:m.machine,name:t("machine",{n:m.machine+1}),on:m.machine===machine,
      blocks:[...m.cities.filter(c=>m.downloads[c]).map(c=>({a:m.downloads[c].started,b:m.downloads[c].ended,color:"#8fa3ac",tip:`${t("lDown")}, ${cityName(c)}: ${(m.downloads[c].ended-m.downloads[c].started).toFixed(1)} s`})),...m.cities.filter(c=>m.phases[c]).map(c=>({a:m.phases[c].started,b:m.phases[c].ended,color:"#1d5f8a",text:cityName(c),tip:`${cityName(c)}: ${(m.phases[c].ended-m.phases[c].started).toFixed(1)} s`}))]})),end,{rh:34,label:t("lAll"),pick:i=>{machine=i;drawAll();drawOne();$("g-all").querySelector(`[data-i="${i}"]`)?.focus({preventScroll:true})}});
    if(!T.machines.some(m=>m.machine===machine))machine=T.machines[0].machine;drawAll();drawOne();
  }
  if(d.crash){document.querySelectorAll("#c-modes button").forEach(b=>b.onclick=()=>{crashMode=b.dataset.m;drawCrash(d.crash)});drawCrash(d.crash)}
  const sp=(id,rows,k,xn,extra)=>{const N=rows.at(-1)[k];plot($(id),{x0:0,x1:N,h:280,top:N,step:N>5?2:1,label:xn,xname:xn,ticks:rows.map(r=>({x:r[k],text:r[k]})),series:[{pts:[{x:0,y:0},{x:N,y:N}],color:"#7d8f97",dash:1},{pts:rows.map(r=>({x:r[k],y:r.speedup})),color:"#257de0",dots:1},...(extra?[{pts:rows.map(r=>({x:r[k],y:r.speedup_with_setup})),color:"#b5532a",dots:1}]:[])],tip:v=>{const r=rows.reduce((a,b)=>Math.abs(b[k]-v)<Math.abs(a[k]-v)?b:a);return `${xn} ${r[k]}: ${r.speedup}×${extra?` / ${r.speedup_with_setup}×`:""}`}})};
  sp("s-mach",S.machines,"machines",t("xMach"),true);if(S.workers.length)sp("s-work",S.workers,"workers",t("xWork"),false);
  const amdahl=()=>{
    const s=$("r-s").value/100,n=+$("r-n").value,f=x=>1/(s+(1-s)/x),X=Math.max(12,Math.ceil(n*1.15));
    $("o-s").textContent=$("r-s").value+"%";$("o-n").textContent=n;
    $("a-out").textContent=t(s?"aOut":"aNoLimit",{n,s:f(n).toFixed(1),m:s?(1/s).toFixed(1):""});
    const pts=[];for(let i=0;i<=80;i++){const x=1+(X-1)*i/80;pts.push({x,y:f(x)})}pts.push({x:n,y:f(n)});pts.sort((a,b)=>a.x-b.x);
    const st=[1,2,5,10,20].find(v=>X/v<=10);
    plot($("a-chart"),{x0:1,x1:X,h:300,label:t("aTitle"),xname:t("xMach"),ticks:Array.from({length:Math.floor(X/st)},(_,i)=>(i+1)*st).map(x=>({x,text:x})),mark:{x:n,text:""},series:[{pts,color:"#1d5f8a"},{pts:S.machines.map(m=>({x:m.machines,y:m.speedup})),color:"#f47230",dots:1,dotsOnly:1}],tip:v=>`${t("xMach")} ${Math.round(v)}: ${f(v).toFixed(1)}×`});
  };
  $("r-s").oninput=$("r-n").oninput=amdahl;amdahl();
}

/* ---------- get the app ---------- */
let offer=null;
const APPLE=/iPhone|iPad/.test(navigator.userAgent);
$("use-alert").hidden=/ClearSkyApp/.test(navigator.userAgent);
$("get").hidden=/ClearSkyApp/.test(navigator.userAgent)||matchMedia("(display-mode: standalone)").matches;
if(APPLE){$("get-apk").hidden=true;$("get-how").hidden=false}
addEventListener("beforeinstallprompt",e=>{e.preventDefault();offer=e;$("get-web").hidden=false});
addEventListener("appinstalled",()=>{$("get-web").hidden=true});
$("get-web").onclick=async()=>{if(!offer)return;offer.prompt();await offer.userChoice;offer=null;$("get-web").hidden=true};

/* ---------- language, pages ---------- */
function route(){
  const h=location.hash.slice(1),page=PAGES.includes(h)?h:"forecast";
  for(const p of ["forecast",...PAGES])$(p).hidden=p!==page;
  document.querySelectorAll("nav a").forEach(a=>{const on=a.dataset.page===(ABOUT.includes(page)?"about":page)||a.dataset.tab===page;a.classList.toggle("on",on);if(on)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current")});
  $("tabs").hidden=!ABOUT.includes(page);
  if(page==="forecast")return forecastPage();
  if(page==="cities")return citiesPage();
  return page==="lab"?labPage():page==="sensors"?sensorsPage():monitoringPage();
}
function setLanguage(){
  document.documentElement.lang=lang;document.documentElement.dir=lang==="ur"?"rtl":"ltr";document.title=t("title");
  document.querySelectorAll("[data-t]").forEach(e=>e.textContent=t(e.dataset.t));
  $("lang").setAttribute("aria-label",t("otherLabel"));$("lang").lang=lang==="en"?"ur":"en";
  route();
}
$("lang").onclick=()=>{lang=lang==="en"?"ur":"en";try{localStorage.setItem("lang",lang)}catch(e){}setLanguage()};
document.querySelectorAll('[data-page=forecast]').forEach(a=>a.onclick=e=>{e.preventDefault();location.hash=current||"lahore";scrollTo(0,0)});
addEventListener("hashchange",()=>{const h=location.hash.slice(1);if(!$("forecast").hidden&&data&&!PAGES.includes(h)){show(h);return}route();scrollTo(0,0)});
let width=innerWidth,timer;addEventListener("resize",()=>{if(innerWidth===width)return;width=innerWidth;clearTimeout(timer);timer=setTimeout(route,150)});
setLanguage();

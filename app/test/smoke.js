// Smoke and security test for the LFC Tracker site. Run: node test/smoke.js [siteDir]. Exits 1 on any failure.
const {chromium}=require("playwright");const fs=require("fs");const path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");
const good=fs.readFileSync(SITE+"/data.json","utf8");
const sum=JSON.parse(fs.readFileSync(path.join(__dirname,"espn-sample.json"),"utf8"));
const X='<img src=x onerror="window.pwned=1">';
function evil(){const d=JSON.parse(good);d.updated="2099-01-01T00:00:00Z";d.updatedLabel=X;
 d.news[0].title=X;d.news[0].url="javascript:window.pwned=1";d.news[0].tier='1" onmouseover="window.pwned=1';
 d.table[0][0]=X;d.table[0][1]=X;if(!(d.fixtures[0].xi||[]).length)d.fixtures[0].xi=[["Alisson",50,92,90]];d.fixtures[0].xi[0][0]=X;d.fixtures[0].xi[0][1]='1;background:url(javascript:1)';d.fixtures[0].meta=[X];
 d.season={updated:X,games:X,league:{xgGames:X,xgf:X,xga:X,xpts:X,pts:X,gfx:X},last5:[[X,X,X,X,X,X],X,null],style:[[X,1,2,0],[X,X,X],X],makers:[[X,1,2,3],[X,X,X,X],X]};{const k0=Object.keys(d.players)[0];d.players[k0].xa=X;d.players[k0].min=X;d.players[k0].apps=X;}
 d.out="not an array";d.record=[{match:X,right:X,of:11,model:X}];d["__proto__"]={polluted:1};
 if(d.model){d.model.games=X;d.model.leagueStarts=[[X,X]];if(d.model.load){const k=Object.keys(d.model.load)[0];d.model.load[k]=[[X,X,"S"],[X,X,X]];}}
 if(d.proj){d.proj.season[0].team=X;d.proj.season[0].pts=X;d.proj.matches[0].score=X;d.proj.matches[0].note=X;d.proj.lfcFinish=[X,50];d.proj.record=[{match:X,pred:X,actual:X,right:true}]}
 if(d.oppAuto&&d.oppAuto.fixtures){const k=Object.keys(d.oppAuto.fixtures)[0];const A=d.oppAuto.fixtures[k];A.team=X;A.xi.xi[0].name=X;A.xi.xi[1].pos=X;A.xi.xi[2].conf=X;A.xi.from=X;A.xi.formation=X;A.xi.swaps=[[X,X,X]];A.patterns.topSwap=[X,X,X];A.patterns.mostOff=[[X,X]];A.patterns.spForKinds=[[X,X]];A.patterns.firstSub=X;A.recent=[[X,X,X,X]];if(d.ratings){d.ratings.games[0].opp=X;d.ratings.games[0].date=X;d.ratings.games[1].gf=X;const k1=Object.keys(d.ratings.players)[0];d.ratings.players[k1][0]=[0,X,X,X,X];d.ratings.players[X]=[[1,7,1,1,1],[99,7,1,0,0],X];}A.h2h=[{date:X,comp:X,ha:X,gf:X,ga:X,res:X,note:X},{date:"2026-01-01",comp:X,ha:"H",gf:X,ga:X,res:"W",note:X}];A.form={liverpool:[{date:X,opp:X,ha:X,gf:X,ga:X,res:"L",comp:X}],opp:X};}if(d.transferModule){const T=d.transferModule;T.next={name:X,opens:X,closes:X};T.windows[1].ins[0]={player:X,pos:X,club:X,fee:X,note:X,url:"javascript:alert(1)",type:X};T.windows[1].outs.push(X,null,{player:5});T.windows.push(X,{name:X,ins:[{player:X,club:X,url:X}],outs:X,loans_out:[{player:X,club:X,ended:X}]});}if(d.academy){const A=d.academy;A.loans[0]={player:X,pos:X,club:X,league:X,found:true,apps:X,subs:X,goals:X,assists:X,yc:X,rc:X,week:[X,X,X]};A.loans.push(X,null,{player:X,found:false,club:X});A.young.push({player:X,age:X,pos:X,apps:X},X);}d.bookings={played:X,games:X,players:[{name:X,yc:X,rc:X,risk:X,ban:X},X,null,{name:"Ok",yc:4,rc:1,risk:""}]};if(d.reports){const g=d.reports.games[0];g.opp=X;g.head=X;g.comp=X;g.venue=X;g.id=X;g.gf=X;g.pens=[X,X];g.ev.push([X,"goal","L",X,X],[X,"og","O",X,X],[X,"sub","L",X,X],[X,X,X,X,X],X,null);g.st={possessionPct:[X,X],totalShots:X,[X]:[1,2]};g.pred={win:X,score:X,right:X};g.xi=[X,X];d.reports.labels.push([X,X],X);d.reports.games.push(X,null,{ev:X},{id:"1",ev:[],opp:X,ha:X,date:X});}
 return JSON.stringify(d).replace('"__proto__":{"polluted":1}','"__proto__":{"polluted":1}');}
function broken(){const d=JSON.parse(good);d.updated="2099-01-01T00:00:00Z";d.fixtures=[{}];return JSON.stringify(d)}
const cases={good,evil:evil(),broken:broken(),garbage:"{not json"};
(async()=>{
 const b=await chromium.launch();let fail=0;
 for(const [name,body] of Object.entries(cases)){
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:1});
  const p=await ctx.newPage();const errs=[];
  p.on("pageerror",e=>errs.push("JS: "+e.message));
  p.on("console",m=>{if(m.type()==="error")errs.push("console: "+m.text())});
  await p.clock.install({time:new Date(+new Date(JSON.parse(good).fixtures[0].ko)+40*60e3)});
  await p.route("**/*",async r=>{const u=r.request().url();
   if(u.startsWith("http://app.test/")){const f=u.replace("http://app.test/","").split("?")[0]||"index.html";
     if(f==="data.json")return r.fulfill({body,contentType:"application/json"});
     const fp=path.join(SITE,f);if(fs.existsSync(fp))return r.fulfill({path:fp});return r.fulfill({status:404,body:""})}
   if(u.includes("site.api.espn.com")){const s=JSON.parse(JSON.stringify(sum));if(name==="evil"){const ro=(s.rosters||[]).find(t=>/Liverpool/.test(t.team.displayName));if(ro){ro.roster[1].athlete.displayName=X;ro.roster[1].jersey=X;ro.roster[1].position.abbreviation=X;ro.formation=X;}(s.keyEvents||[]).push({text:"Substitution, Liverpool. "+X+" replaces "+X+".",type:{type:"substitution"},clock:{displayValue:X},participants:[{athlete:{displayName:X}},{athlete:{displayName:X}}]});(s.commentary||[]).push({text:X,time:{displayValue:X}});(s.keyEvents||[]).push({text:X,clock:{displayValue:X},type:{type:"goal"},team:{displayName:X}});}return r.fulfill({body:JSON.stringify(s),contentType:"application/json",headers:{"access-control-allow-origin":"*"}})}
   if(/fonts\.(googleapis|gstatic)/.test(u))return r.fulfill({body:"",contentType:"text/css"});
   if(/^https:\/\/[a-z0-9-]+(\.[a-z0-9-]+)*\.workers\.dev\/lineup\?id=\d+$/.test(u))return r.fulfill({body:name==="evil"?JSON.stringify({xi:Array(11).fill(X),subs:[X,5,null],src:X}):"{}",contentType:"application/json",headers:{"access-control-allow-origin":"*"}});
   errs.push("JS: unexpected request "+u);return r.abort()});
  await p.addInitScript(()=>{window.__csp=[];document.addEventListener("securitypolicyviolation",e=>window.__csp.push(e.violatedDirective+" "+e.blockedURI))});
  await p.goto("http://app.test/index.html");await p.waitForTimeout(1500);
  const out={};
  for(const t of ["lineups","injuries","stats","news","rumours","fixtures","more","reports","academy"]){await p.evaluate(t=>location.hash=t,t);await p.waitForTimeout(150);
   out[t]=await p.evaluate(t=>{const s=document.getElementById("v-"+t);return s?s.innerText.length:-1},t)}
  out.navFit=await p.evaluate(()=>[...document.querySelectorAll("nav a")].every(a=>a.scrollWidth<=a.clientWidth+1));if(!out.navFit)errs.push("JS: bottom tab labels don't fit");out.titleFit=await p.evaluate(()=>{const h=document.querySelector("header h1");return h.scrollWidth<=h.clientWidth+1});if(!out.titleFit)errs.push("JS: title cut off");
  out.theme=await p.evaluate(()=>{const bg=()=>getComputedStyle(document.body).backgroundColor;const a=bg();document.getElementById("theme").click();const c=bg();document.getElementById("theme").click();return a!==c&&bg()===a});if(!out.theme)errs.push("JS: light/dark toggle broken");
  out.settings=await p.evaluate(async()=>{document.getElementById("setbtn").click();await new Promise(r=>setTimeout(r,150));const v=document.getElementById("v-settings");const r={shown:v.classList.contains("on"),theme:v.querySelectorAll("#themeseg button").length,alertsInFixtures:!!document.querySelector("#v-fixtures #pushbox")};
   v.querySelector('#themeseg [data-t="dark"]').click();r.dark=getComputedStyle(document.body).backgroundColor;v.querySelector('#themeseg [data-t="auto"]').click();location.hash="lineups";return r});
  if(!out.settings.shown||out.settings.theme!==3||out.settings.alertsInFixtures)errs.push("JS: settings page broken");
  out.chips=await p.locator(".pitch .chip").count();
  await p.evaluate(()=>location.hash="lineups");await p.waitForTimeout(150);
  out.toggleGone=!(await p.locator("#xiview").count());out.trend=await p.locator("#rec .cr").count();out.learnTitle=await p.evaluate(()=>{const e=document.querySelector("#modelsec h2");return e?e.textContent:""});
  if(!out.toggleGone)errs.push("JS: old two-pick toggle still there");if(!out.trend)errs.push("JS: accuracy trend missing");if(!/learns/.test(out.learnTitle))errs.push("JS: learning section missing");
  await p.evaluate(()=>location.hash="lineups");await p.waitForTimeout(150);
  for(const i of [0,1,2]){const btn=p.locator("#fx button").nth(i);if(await btn.count()){await btn.click({timeout:3000});await p.waitForTimeout(100);out["away"+i]=await p.evaluate(()=>document.querySelector(".pitch").classList.contains("away"))}}
  await p.locator("#fx button").first().click({timeout:3000});
  await p.evaluate(()=>location.hash="lineups");await p.locator("#fx button").first().click({timeout:3000});await p.waitForTimeout(200);
  out.confTab=await p.locator("#xit").isVisible();out.confPressed=await p.locator('#xit button[data-v="conf"]').getAttribute("aria-pressed");
  out.ratings=await p.locator(".pitch .chip .rt").count();out.subOff=await p.locator(".pitch .chip .so").count();out.cards=await p.locator(".pitch .chip .cd").count();out.subsUsed=await p.locator("#subsbar button").count();
  if(out.confTab){await p.locator('#xit button[data-v="pred"]').click();await p.waitForTimeout(100);out.predPct=await p.locator(".pitch .chip .cf").count();out.tick=await p.locator("#ticknote").isVisible();if(name!=="evil"&&!out.tick)errs.push("JS: tick explainer missing");await p.locator('#xit button[data-v="conf"]').click();await p.waitForTimeout(100);}
  if(name!=="evil"){if(!out.confTab||out.confPressed!=="true")errs.push("JS: confirmed tab not shown first");if(out.ratings<11)errs.push("JS: ratings missing");if(!out.subOff||!out.cards||!out.subsUsed)errs.push("JS: subs/cards missing");if(out.predPct!==11)errs.push("JS: predicted tab broken");}
  await p.evaluate(()=>location.hash="lineups");await p.waitForTimeout(100);
  out.mtLive=await p.locator('#mt button[data-v="live"]').getAttribute("aria-pressed");if(name!=="evil"&&out.mtLive!=="true")errs.push("JS: match panel not on Live during the game");
  if(await p.locator("#mt").isVisible()){await p.locator('#mt button[data-v="pred"]').click();await p.waitForTimeout(100)}
  out.mpred=(await p.locator("#mpred").isVisible())?(await p.locator("#mpred .sc").innerText()):"";
  out.oppXI=await p.locator("#oppauto .opitch .od").count();out.oppPat=await p.locator("#oppauto .pat tbody tr").count();out.h2h=await p.locator("#oppauto .h2h li").count();out.ratRows=await p.locator("#rat details").count();out.xfer=await p.locator("#xlist li").count();if(name!=="evil"&&out.xfer<20)errs.push("JS: transfer tracker missing");out.acl=await p.locator("#acloans .acc").count();out.acy=await p.locator("#acyoung div").count();if(name!=="evil"&&(out.acl<8||out.acy<5))errs.push("JS: academy page missing");out.cfkey=await p.evaluate(()=>{const k=document.getElementById("cfkey");return !!k&&!k.hidden});out.book=await p.locator("#bookings li").count();if(name!=="evil"&&out.book<5)errs.push("JS: suspension watch missing");out.mr=await p.locator("#mrlist details.mr").count();out.mrTl=await p.locator("#mrlist details.mr[open] .tl div").count();out.mrSt=await p.locator("#mrlist details.mr[open] .mst div").count();if(name!=="evil"&&(out.mr<10||out.mrTl<3||out.mrSt<8))errs.push("JS: match reports missing");if(name!=="evil"&&out.ratRows<11)errs.push("JS: ratings history missing");out.formChips=await p.locator("#oppauto .h2h .fr .form span").count();if(name!=="evil"&&(out.h2h<1||out.formChips<2))errs.push("JS: head to head or form missing");if(name!=="evil"&&(out.oppXI!==11||out.oppPat!==6))errs.push("JS: opponent XI or patterns missing");
  await p.locator(".pitch .chip").nth(3).click({timeout:3000});await p.waitForTimeout(100);out.strip=await p.locator("#card .strip span").count();
  await p.evaluate(()=>location.hash="stats");await p.waitForTimeout(150);
  out.projRows=await p.locator("#pj tbody tr").count();out.finBars=await p.locator("#fin div").count();
  if(name!=="evil"){if(!out.mpred)errs.push("JS: match prediction missing");if(out.strip!==8)errs.push("JS: workload strip missing");if(out.projRows!==20)errs.push("JS: projection table has "+out.projRows+" rows");}
  out.mfigs=(await p.locator("#mfigs").innerText()).replace(/\s+/g," ").slice(0,120);
  out.moments=await p.evaluate(()=>{const h=[...document.querySelectorAll("#lbody .lsub")].map(x=>x.textContent);const m=[...document.querySelectorAll("#lbody ul.lev")][0];const mins=m?[...m.querySelectorAll(".m")].map(x=>parseInt(x.textContent)||0):[];return{h,first:mins[0],last:mins[mins.length-1]}});
  if(name!=="evil"&&(!out.moments.h.includes("Key moments")||!(out.moments.first>=out.moments.last)))errs.push("JS: key moments heading/order wrong");
  out.sb=await p.evaluate(()=>{const s=document.querySelector("#lscore .sb");return s?[s.querySelector(".sc").textContent,s.querySelector(".ck").textContent]:null});if(name!=="evil"&&(!out.sb||!/\d–\d/.test(out.sb[0])))errs.push("JS: scoreboard missing");
  out.live=(await p.locator("#lscore").innerText()).replace(/\s+/g," ");
  out.upd=await p.locator("#upd").innerText();
  out.injected=await p.evaluate(()=>document.querySelectorAll("img[src=x]").length);
  out.pwned=await p.evaluate(()=>!!window.pwned);out.polluted=await p.evaluate(()=>({}).polluted===1);
  out.csp=await p.evaluate(()=>window.__csp);
  out.badLinks=await p.evaluate(()=>[...document.querySelectorAll("a[href]")].map(a=>a.getAttribute("href")).filter(h=>!/^(https:|#)/.test(h)&&h!=="webcal://lancerfy.github.io/lfc-tracker/fixtures.ics"));
  if(name==="good"){await p.evaluate(()=>{location.hash="lineups";scrollTo(0,0)});await p.waitForTimeout(200);await ctx.close().catch(()=>{})}
  console.log("==",name,JSON.stringify(out));if(errs.length)console.log("  errors:",errs.slice(0,8));
  const empty=["lineups","injuries","stats","news","rumours","fixtures","reports"].filter(t=>out[t]<200);if(empty.length)errs.push("JS: empty tabs "+empty);if(out.chips!==11)errs.push("JS: pitch has "+out.chips+" players");
  if(out.badLinks.length||out.injected||out.pwned||out.polluted||out.csp.length||errs.some(e=>e.startsWith("JS")))fail++;
  await ctx.close().catch(()=>{});
 }
 await b.close();console.log(fail?"FAIL "+fail:"ALL PASS");process.exit(fail?1:0)})();

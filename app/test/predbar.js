// The win/draw/loss bar on the prediction card: no label may spill out of its segment on a narrow phone, and the key under it shows all three figures.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");
const base=JSON.parse(fs.readFileSync(path.join(SITE,"data.json"),"utf8"));
(async()=>{const b=await chromium.launch();const errs=[],res=[];
for(const [w,d,l] of [[70,17,12],[85,10,5],[30,27,42],[96,3,1],[34,33,33]]){
 const data=JSON.parse(JSON.stringify(base));const f=data.fixtures[0];
 data.updated="9999-12-31T00:00:00Z";data.proj=data.proj||{};data.proj.matches=[{id:f.id,win:w,draw:d,loss:l,xgFor:2.4,xgAgainst:0.9,score:[2,0]}];
 const p=await b.newPage({viewport:{width:320,height:700}});p.on("pageerror",e=>errs.push(e.message));
 await p.clock.install({time:new Date(+new Date(f.ko)-3*864e5)});
 await p.route("**/*",r=>{const u=r.request().url();if(u.startsWith("http://app.test/")){const rel=u.replace("http://app.test/","").split("?")[0];if(rel==="data.json")return r.fulfill({body:JSON.stringify(data),contentType:"application/json"});const fp=path.join(SITE,rel);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}if(/^https:\/\/(site\.api\.espn\.com|[^/]*workers\.dev)\//.test(u))return r.fulfill({body:"{}",contentType:"application/json",headers:{"access-control-allow-origin":"*"}});return r.abort()});
 await p.goto("http://app.test/index.html");await p.waitForTimeout(1200);
 const r=await p.evaluate(()=>{const el=document.getElementById("mpred");const seg=[...el.querySelectorAll(".wdl span")],key=[...el.querySelectorAll(".wdlkey span")];return{seg:seg.length,fit:[...seg,...key].every(s=>s.scrollWidth<=s.clientWidth+1),key:key.map(s=>s.textContent).join("|"),inside:key.every(s=>s.getBoundingClientRect().right<=el.getBoundingClientRect().right+1)}});
 const ok=r.seg===3&&r.fit&&r.inside&&r.key===`Win ${w}%|Draw ${d}%|Loss ${l}%`;res.push(ok);console.log(w,d,l,JSON.stringify(r),ok?"ok":"BAD");await p.close()}
const ok=res.every(Boolean)&&!errs.length;console.log(errs.join("\n"));console.log(ok?"PREDBAR PASS":"PREDBAR FAIL");await b.close();process.exit(ok?0:1)})();

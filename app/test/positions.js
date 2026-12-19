// Checks the confirmed pitch against a live ESPN sample: defenders in left-to-right order, goal and assist markers present.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");const sum=fs.readFileSync(path.join(__dirname,"espn-live-sample.json"),"utf8");
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:390,height:844}});const errs=[];p.on("pageerror",e=>errs.push(e.message));
const ko0=JSON.parse(fs.readFileSync(path.join(SITE,"data.json"),"utf8")).fixtures[0].ko;await p.clock.install({time:new Date(+new Date(ko0)+50*60e3)});
await p.route("**/*",r=>{const u=r.request().url();if(u.includes("site.api.espn.com"))return r.fulfill({body:sum,contentType:"application/json",headers:{"access-control-allow-origin":"*"}});if(u.startsWith("http://app.test/")){const fp=path.join(SITE,u.replace("http://app.test/","").split("?")[0]);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}return r.abort()});
await p.goto("http://app.test/index.html");await p.waitForTimeout(1500);
const res=await p.evaluate(()=>{const xs={};document.querySelectorAll(".pitch .chip").forEach(c=>xs[c.dataset.n]=parseFloat(c.style.left));return{xs,goals:document.querySelectorAll(".pitch .chip .info .gl").length,assists:document.querySelectorAll(".pitch .chip .info .as").length}});
const x=res.xs,order=["Tsimikas","Gomez","Araujo","Frimpong"].map(n=>x[n]);
const ok=order.every((v,i)=>v!=null&&(i===0||v>order[i-1]))&&res.goals>=2&&res.assists>=2&&!errs.length;
console.log(JSON.stringify({order,goals:res.goals,assists:res.assists,errs}));console.log(ok?"POSITIONS PASS":"POSITIONS FAIL");await b.close();process.exit(ok?0:1)})();

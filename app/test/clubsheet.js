// The club's team sheet (via the alert service's /lineup) shows in the app while ESPN's feed has no line-up yet,
// and the Predicted / Confirmed toggle works both ways. Hostile names stay text.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path");
// builds a copy of the app whose next game has no confirmed team yet
const os=require("os"),cp=require("child_process");const APP=path.join(__dirname,"..");const T=fs.mkdtempSync(path.join(os.tmpdir(),"lfc-cs-"));
cp.execSync(`tar -C "${APP}" --exclude=./site --exclude=./node_modules -cf - . | tar -C "${T}" -xf -`);
{const d=JSON.parse(fs.readFileSync(path.join(T,"data.json"),"utf8"));const g=d.fixtures[0];delete g.confirmed;delete g.confirmedPos;delete g.confirmedBench;fs.writeFileSync(path.join(T,"data.json"),JSON.stringify(d))}
cp.execSync("python3 -I build.py",{cwd:T,stdio:"ignore"});const SITE=path.join(T,"site");
const data=JSON.parse(fs.readFileSync(path.join(SITE,"data.json"),"utf8"));const f0=data.fixtures[0];
const empty=JSON.parse(fs.readFileSync(path.join(__dirname,"espn-live-sample.json"),"utf8"));empty.rosters=[];empty.keyEvents=[];empty.header.competitions[0].status.type.state="pre";
const XI=["Alisson Becker","Szoboszlai","Araujo","Jacquet","Kerkez","Mac Allister","Nyoni","Gakpo","Wirtz","Barcola","<img src=x onerror=window.pwned=1>"];
async function run(sheet){const b=await chromium.launch();const p=await b.newPage({viewport:{width:390,height:844}});const errs=[];p.on("pageerror",e=>errs.push(e.message));
 await p.clock.install({time:new Date(+new Date(f0.ko)-55*60e3)});
 await p.route("**/*",r=>{const u=r.request().url();
  if(u.includes("site.api.espn.com"))return r.fulfill({body:/summary/.test(u)?JSON.stringify(empty):'{"events":[]}',contentType:"application/json",headers:{"access-control-allow-origin":"*"}});
  if(u.includes(".workers.dev/lineup"))return r.fulfill({body:JSON.stringify(sheet),contentType:"application/json",headers:{"access-control-allow-origin":"*"}});
  if(u.startsWith("http://app.test/")){const rel=u.replace("http://app.test/","").split("?")[0];if(rel==="data.json")return r.fulfill({body:JSON.stringify(data),contentType:"application/json"});const fp=path.join(SITE,rel);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}
  return r.abort()});
 await p.goto("http://app.test/index.html#lineups");await p.waitForTimeout(2500);
 const st=()=>p.evaluate(()=>({tog:!document.getElementById("xit").hidden,names:[...document.querySelectorAll("#pitch .chip")].map(c=>c.dataset.n),pos:Object.fromEntries([...document.querySelectorAll("#pitch .chip")].map(c=>[c.dataset.n,[parseFloat(c.style.left),parseFloat(c.style.top)]])),note:document.getElementById("pnote").textContent,pwned:!!window.pwned}));
 const a=await st();let b2=null,c=null;
 if(a.tog){await p.click('#xit button[data-v=pred]');await p.waitForTimeout(300);b2=await st();await p.click('#xit button[data-v=conf]');await p.waitForTimeout(300);c=await st()}
 await b.close();return{a,b:b2,c,errs}}
(async()=>{
 const r1=await run({xi:XI,subs:["Gomez","Muñoz"]}),r0=await run({});
 const R=[["Alisson Becker"],["Milos Kerkez","Jérémy Jacquet","Ronald Araujo","Dominik Szoboszlai"],["Trey Nyoni","Alexis Mac Allister"],["Cody Gakpo","Florian Wirtz","Bradley Barcola"],["Alexander Isak"]];
 const r2=await run({xi:R.flat(),subs:[],rows:R,formation:"4-2-3-1",src:"pl"});const P=r2.a.pos;
 const ok2=P.Szoboszlai&&P.Kerkez&&P.Szoboszlai[0]>P.Araujo[0]&&P.Kerkez[0]<P.Jacquet[0]&&P.Szoboszlai[1]===P.Kerkez[1]&&P.Isak[1]<P.Wirtz[1]&&P.Wirtz[1]<P.Nyoni[1]&&P.Alisson[1]>P.Kerkez[1]&&/4-2-3-1/.test(r2.a.note)&&!r2.errs.length;
 console.log(JSON.stringify({rows:P}));
 const ok=r1.a.tog&&r1.a.names.includes("Szoboszlai")&&r1.a.names.includes("Alisson")&&r1.a.names.length===11&&r1.b&&r1.b.names.join()!==r1.a.names.join()&&r1.c&&r1.c.names.includes("Szoboszlai")&&!r1.a.pwned&&!r1.c.pwned&&!r1.errs.length
  &&!r0.a.tog&&r0.a.names.length===11&&!r0.errs.length&&ok2;
 console.log(JSON.stringify({r1,r0}));console.log(ok?"CLUBSHEET PASS":"CLUBSHEET FAIL");fs.rmSync(T,{recursive:true,force:true});process.exit(ok?0:1)})();

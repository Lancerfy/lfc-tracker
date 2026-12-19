// Suspension watch counts a booking the moment ESPN's live feed shows it: Araujo's 5th league yellow
// (Liverpool v Spurs, 19 Dec 2026) turns "one away" into "Suspended" while the game is on. Hostile names stay text.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path"),os=require("os"),cp=require("child_process");
const APP=path.join(__dirname,"..");const T=fs.mkdtempSync(path.join(os.tmpdir(),"lfc-bk-"));
cp.execSync(`tar -C "${APP}" --exclude=./site --exclude=./node_modules -cf - . | tar -C "${T}" -xf -`);
const sum=JSON.parse(fs.readFileSync(path.join(__dirname,"espn-cards-sample.json"),"utf8"));const EID=String(sum.header.id||"401879200");
{const d=JSON.parse(fs.readFileSync(path.join(T,"data.json"),"utf8"));
 d.fixtures[0].espn={league:"eng.1",id:EID};d.fixtures[0].ko="2026-12-19T17:30:00Z";delete d.fixtures[0].confirmed;
 d.bookings={played:15,games:["1"],players:[{name:"Araujo",yc:4,rc:0,risk:"x",ban:""},{name:"Kerkez",yc:3,rc:0,risk:"",ban:""},{name:"<img src=x onerror=window.pwned=1>",yc:1,rc:0,risk:"",ban:""}]};
 fs.writeFileSync(path.join(T,"data.json"),JSON.stringify(d))}
cp.execSync("python3 -I build.py",{cwd:T,stdio:"ignore"});const SITE=path.join(T,"site");
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:390,height:844}});const errs=[];p.on("pageerror",e=>errs.push(e.message));
 await p.clock.install({time:new Date("2026-12-19T18:50:00Z")});
 await p.route("**/*",r=>{const u=r.request().url();
  if(u.includes("site.api.espn.com"))return r.fulfill({body:/summary/.test(u)?JSON.stringify(sum):'{"events":[]}',contentType:"application/json",headers:{"access-control-allow-origin":"*"}});
  if(u.startsWith("http://app.test/")){const fp=path.join(SITE,u.replace("http://app.test/","").split("?")[0].split("#")[0]);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}
  return r.abort()});
 await p.goto("http://app.test/index.html#injuries");await p.waitForTimeout(2500);
 const out=await p.evaluate(()=>({txt:document.getElementById("bookings").innerText,pwned:!!window.pwned}));
 await b.close();fs.rmSync(T,{recursive:true,force:true});
 const ok=/Araujo\s*Suspended[\s\S]*5th league booking/.test(out.txt)&&/Kerkez[\s\S]*4 league bookings \(live\)/.test(out.txt)&&/16 games played/.test(out.txt)&&!out.pwned&&!errs.length;
 console.log(JSON.stringify({txt:out.txt.slice(0,400),errs}));console.log(ok?"BOOKINGS LIVE PASS":"BOOKINGS LIVE FAIL");process.exit(ok?0:1)})();

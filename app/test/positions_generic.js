// Hull v Liverpool, 26 Dec 2026. ESPN first gave only G/D/M/F as positions, then real ones; both listed a 4-3-3, which
// TV showed as Liverpool's usual 4-2-3-1. The confirmed pitch must show proper rows, left to right, in a 4-2-3-1 with
// Szoboszlai (the midfielder with the most starts as the 10) behind Isak.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");const CASES=[["espn-generic-sample.json",[["Kerkez","Jacquet","Gomez","Frimpong"],["Mac Allister","Nyoni"],["Ngumoha","Szoboszlai","Muñoz"],["Isak"]]],
 ["espn-live-433-sample.json",[["Kerkez","Jacquet","Gomez","Frimpong"],["Mac Allister","Nyoni"],["Muñoz","Szoboszlai","Ngumoha"],["Isak"]]]];
let allBad=[];
(async()=>{for(const [file,rows] of CASES){const sum=fs.readFileSync(path.join(__dirname,file),"utf8");const b=await chromium.launch();const p=await b.newPage({viewport:{width:390,height:844}});const errs=[];p.on("pageerror",e=>errs.push(e.message));
const ko0=JSON.parse(fs.readFileSync(path.join(SITE,"data.json"),"utf8")).fixtures[0].ko;await p.clock.install({time:new Date(+new Date(ko0)-40*60e3)});
await p.route("**/*",r=>{const u=r.request().url();if(u.includes("site.api.espn.com"))return r.fulfill({body:sum,contentType:"application/json",headers:{"access-control-allow-origin":"*"}});if(u.startsWith("http://app.test/")){const fp=path.join(SITE,u.replace("http://app.test/","").split("?")[0]);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}return r.abort()});
await p.goto("http://app.test/index.html");await p.waitForTimeout(1500);
const res=await p.evaluate(()=>{const o={};document.querySelectorAll(".pitch .chip").forEach(c=>o[c.dataset.n]=[parseFloat(c.style.left),parseFloat(c.style.top)]);
 const r=[...document.querySelectorAll(".pitch .chip")].map(c=>c.getBoundingClientRect());let over=0;for(let i=0;i<r.length;i++)for(let j=i+1;j<r.length;j++){const a=r[i],c=r[j];if(a.left<c.right-2&&c.left<a.right-2&&a.top<c.bottom-2&&c.top<a.bottom-2)over++}return{o,over}});
const P=res.o,bad=[];
for(const r of rows){const ys=new Set(r.map(n=>P[n]&&P[n][1]));if(ys.size!==1||ys.has(undefined))bad.push("row not level: "+r.join(", "));
 r.forEach((n,i)=>{if(i&&!(P[n]&&P[r[i-1]]&&P[n][0]>P[r[i-1]][0]))bad.push(`${n} not right of ${r[i-1]}`)})}
const y=rows.map(r=>P[r[0]]&&P[r[0]][1]);if(!(P.Alisson&&P.Alisson[1]>y[0]&&y.every((v,i)=>!i||v<y[i-1])))bad.push("rows not in order from the keeper up: "+JSON.stringify(y));
const note=await p.evaluate(()=>document.getElementById("pnote").textContent);if(!/4-2-3-1/.test(note))bad.push("note doesn't say 4-2-3-1: "+note);
if(errs.length)bad.push(...errs);
await b.close();allBad.push(...bad.map(x=>file+": "+x))}
console.log(allBad.length?"GENERIC POSITIONS FAIL\n - "+allBad.join("\n - "):"GENERIC POSITIONS PASS");process.exit(allBad.length?1:0)})();

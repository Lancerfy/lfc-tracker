// ESPN sometimes gives only G/D/M/F as positions (Hull v Liverpool, 26 Dec 2026, 4-3-3). The confirmed pitch must still
// show a back four, a midfield three and a front three in proper rows, left to right.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");const sum=fs.readFileSync(path.join(__dirname,"espn-generic-sample.json"),"utf8");
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:390,height:844}});const errs=[];p.on("pageerror",e=>errs.push(e.message));
const ko0=JSON.parse(fs.readFileSync(path.join(SITE,"data.json"),"utf8")).fixtures[0].ko;await p.clock.install({time:new Date(+new Date(ko0)-40*60e3)});
await p.route("**/*",r=>{const u=r.request().url();if(u.includes("site.api.espn.com"))return r.fulfill({body:sum,contentType:"application/json",headers:{"access-control-allow-origin":"*"}});if(u.startsWith("http://app.test/")){const fp=path.join(SITE,u.replace("http://app.test/","").split("?")[0]);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}return r.abort()});
await p.goto("http://app.test/index.html");await p.waitForTimeout(1500);
const res=await p.evaluate(()=>{const o={};document.querySelectorAll(".pitch .chip").forEach(c=>o[c.dataset.n]=[parseFloat(c.style.left),parseFloat(c.style.top)]);
 const r=[...document.querySelectorAll(".pitch .chip")].map(c=>c.getBoundingClientRect());let over=0;for(let i=0;i<r.length;i++)for(let j=i+1;j<r.length;j++){const a=r[i],c=r[j];if(a.left<c.right-2&&c.left<a.right-2&&a.top<c.bottom-2&&c.top<a.bottom-2)over++}return{o,over}});
const rows=[["Kerkez","Jacquet","Gomez","Frimpong"],["Mac Allister","Nyoni","Szoboszlai"],["Ngumoha","Isak","Muñoz"]],P=res.o,bad=[];
for(const r of rows){const ys=new Set(r.map(n=>P[n]&&P[n][1]));if(ys.size!==1||ys.has(undefined))bad.push("row not level: "+r.join(", "));
 r.forEach((n,i)=>{if(i&&!(P[n]&&P[r[i-1]]&&P[n][0]>P[r[i-1]][0]))bad.push(`${n} not right of ${r[i-1]}`)})}
const y=rows.map(r=>P[r[0]]&&P[r[0]][1]);if(!(P.Alisson&&P.Alisson[1]>y[0]&&y[0]>y[1]&&y[1]>y[2]))bad.push("rows not in order keeper, defence, midfield, attack: "+JSON.stringify(y));
if(errs.length)bad.push(...errs);
console.log(bad.length?"GENERIC POSITIONS FAIL\n - "+bad.join("\n - "):"GENERIC POSITIONS PASS");await b.close();process.exit(bad.length?1:0)})();

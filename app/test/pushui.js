// Alerts test: builds a copy of the site with an alert service configured, then checks the
// "Turn on alerts" flow, the CSP, and that a push shows a plain-text notification from data.json.
const {chromium}=require("playwright");const http=require("http"),fs=require("fs"),path=require("path"),os=require("os"),cp=require("child_process");
const SRC=path.join(__dirname,"..");const T=fs.mkdtempSync(path.join(os.tmpdir(),"lfcpush-"));
for(const f of ["template.html","data.json","model.json","projections.json","oppauto.json","build.py","ics.py","sw.template.js"])if(fs.existsSync(path.join(SRC,f)))fs.copyFileSync(path.join(SRC,f),path.join(T,f));
fs.cpSync(path.join(SRC,"site"),path.join(T,"site"),{recursive:true});fs.mkdirSync(path.join(T,"push"));
const W="https://lfc-alerts.test.workers.dev";fs.writeFileSync(path.join(T,"push","config.json"),JSON.stringify({url:W}));
const X='<img src=x onerror="window.pwned=1">';
const d=JSON.parse(fs.readFileSync(path.join(T,"data.json"),"utf8"));d.push={id:"t1",title:X+"T".repeat(200),body:"Body "+X,url:"javascript:alert(1)"};fs.writeFileSync(path.join(T,"data.json"),JSON.stringify(d));
cp.execFileSync("python3",["-I",path.join(T,"build.py")]);
const SITE=path.join(T,"site");const csp=fs.readFileSync(path.join(SITE,"index.html"),"utf8").match(/connect-src[^;]*/)[0];
const types={".html":"text/html",".js":"text/javascript",".json":"application/json",".png":"image/png",".webmanifest":"application/manifest+json"};
const srv=http.createServer((q,r)=>{let f=decodeURIComponent(q.url.split("?")[0]);if(f==="/")f="/index.html";const fp=path.join(SITE,path.normalize(f));
 if(!fp.startsWith(SITE)||!fs.existsSync(fp)){r.writeHead(404);return r.end()}r.writeHead(200,{"content-type":types[path.extname(fp)]||"application/octet-stream"});fs.createReadStream(fp).pipe(r)});
srv.listen(0,"127.0.0.1",async()=>{const port=srv.address().port,origin=`http://127.0.0.1:${port}`;const errs=[],calls=[];let fail=0;const ok=(c,m)=>{if(!c){fail++;console.log("FAIL",m)}};
 const b=await chromium.launch();const ctx=await b.newContext();await ctx.grantPermissions(["notifications"],{origin});
 await ctx.route(/fonts\.|espn/,r=>r.abort());
 await ctx.route(W+"/**",async r=>{const q=r.request();calls.push([q.method(),new URL(q.url()).pathname,q.postData()]);
  if(q.method()==="OPTIONS")return r.fulfill({status:204,headers:{"access-control-allow-origin":origin,"access-control-allow-headers":"Content-Type","access-control-allow-methods":"GET, POST"}});
  const body=new URL(q.url()).pathname==="/vapid"?{key:"B"+"A".repeat(86)}:{ok:true};return r.fulfill({body:JSON.stringify(body),contentType:"application/json",headers:{"access-control-allow-origin":origin}})});
 const p=await ctx.newPage();p.on("pageerror",e=>errs.push(e.message));
 await p.addInitScript(()=>{window.__csp=[];document.addEventListener("securitypolicyviolation",e=>window.__csp.push(e.violatedDirective+" "+e.blockedURI));
  const mk=()=>({endpoint:"https://fcm.googleapis.com/fcm/send/test",toJSON:()=>({endpoint:"https://fcm.googleapis.com/fcm/send/test",keys:{p256dh:"B"+"A".repeat(86),auth:"A".repeat(22)}}),unsubscribe:async()=>{sub=null;sessionStorage.removeItem("sub");return true}});
  let sub=sessionStorage.getItem("sub")?mk():null;PushManager.prototype.getSubscription=async()=>sub;
  PushManager.prototype.subscribe=async o=>{window.__key=o.applicationServerKey.length;sub=mk();sessionStorage.setItem("sub","1");return sub}});
 await p.goto(origin+"/#settings");await p.evaluate(()=>navigator.serviceWorker.ready);await p.waitForTimeout(800);
 ok(await p.locator("#pushbox").isVisible(),"alerts box visible");ok((await p.locator("#pushbtn").innerText())==="Turn on alerts","button says turn on");
 await p.locator("#pushbtn").click();await p.waitForTimeout(600);
 ok((await p.locator("#pushbtn").innerText())==="Turn off alerts","button flips to off: "+await p.locator("#pushst").innerText());
 ok(await p.evaluate(()=>window.__key)===65,"public key decoded to 65 bytes");
 const sb=calls.filter(c=>c[1]==="/subscribe").map(c=>JSON.parse(c[2])).pop()||{};
 ok(sb.endpoint&&sb.endpoint.startsWith("https://fcm.")&&sb.keys&&sb.keys.auth&&JSON.stringify(Object.keys(sb).sort())==='["endpoint","keys","prefs"]',"sends the endpoint, its keys and the choices only "+JSON.stringify(sb));
 ok(await p.locator("#pprefs input[type=checkbox]").count()===7,"seven alert switches");
 await p.locator('#pprefs input[data-k="goals"]').uncheck();await p.waitForTimeout(400);
 const sb2=calls.filter(c=>c[1]==="/subscribe").map(c=>JSON.parse(c[2])).pop()||{};ok(sb2.prefs&&sb2.prefs.goals===false&&sb2.prefs.ft===true,"switching goals off is saved "+JSON.stringify(sb2.prefs));
 await p.reload();await p.waitForTimeout(800);ok(!(await p.locator('#pprefs input[data-k="goals"]').isChecked()),"choice remembered after reopening");
 await p.locator("#pushbtn").click();await p.waitForTimeout(500);
 ok(calls.some(c=>c[1]==="/unsubscribe"),"turning off tells the service");ok((await p.locator("#pushbtn").innerText())==="Turn on alerts","button back to on");
 ok(!(await p.evaluate(()=>window.__csp)).length,"no CSP violations "+JSON.stringify(await p.evaluate(()=>window.__csp)));ok(csp.includes(W),"CSP allows only the alert service");
 // run the service worker's push handler with this data.json (headless Chromium can't show real notifications)
 {const vm=require("vm");const L={};const shown=[];const self={location:{origin},registration:{scope:origin+"/",showNotification:async(t,o)=>shown.push([t,o])},clients:{claim:()=>0},skipWaiting:()=>0,addEventListener:(t,f)=>L[t]=f};
  vm.runInNewContext(fs.readFileSync(path.join(SITE,"sw.js"),"utf8"),{self,caches:{},URL,fetch:async()=>({json:async()=>JSON.parse(fs.readFileSync(path.join(SITE,"data.json"),"utf8"))})});
  let w;L.push({waitUntil:x=>w=x});await w;const [t,o]=shown[0]||[];
  console.log("notification",JSON.stringify(shown));
  ok(shown.length===1&&t.length<=80&&o.body.length<=200&&o.tag==="t1"&&o.data.url==="./","notification shown, trimmed, unsafe link dropped");
  shown.length=0;vm.runInNewContext(fs.readFileSync(path.join(SITE,"sw.js"),"utf8"),{self,caches:{},URL,fetch:async()=>{throw 0}});L.push({waitUntil:x=>w=x});await w;
  ok(shown.length===1&&shown[0][0]==="Liverpool FC Tracker","offline push still shows a notification");
  shown.length=0;L.push({data:{json:()=>({title:"GOAL! Liverpool 1–0 Spurs",body:"Isak 23'",url:"#lineups",tag:"match-1"})},waitUntil:x=>w=x});await w;
  ok(shown.length===1&&shown[0][0]==="GOAL! Liverpool 1–0 Spurs"&&shown[0][1].tag==="match-1"&&shown[0][1].data.url==="./#lineups","match alert shows its own text");
  shown.length=0;L.push({data:{json:()=>{throw 0}},waitUntil:x=>w=x});await w;ok(shown.length===1,"unreadable alert still shows something")}
 ok(!(await p.evaluate(()=>!!window.pwned)),"no script injection");ok(!errs.length,"page errors "+errs);
 // without a configured service the box stays hidden (the normal smoke test site)
 await b.close();srv.close();fs.rmSync(T,{recursive:true,force:true});console.log(fail?"PUSHUI FAIL "+fail:"PUSHUI PASS");process.exit(fail?1:0)});

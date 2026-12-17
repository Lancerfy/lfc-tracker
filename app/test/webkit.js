// iPhone check in Safari's engine (WebKit): every tab renders, no script errors, and the alerts box
// shows on the Fixtures tab. Runs in GitHub's "iPhone check" job; skipped where WebKit isn't installed.
const pw=require("playwright");const http=require("http"),fs=require("fs"),path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");
const types={".html":"text/html",".js":"text/javascript",".json":"application/json",".png":"image/png",".webmanifest":"application/manifest+json"};
const srv=http.createServer((q,r)=>{let f=decodeURIComponent(q.url.split("?")[0]);if(f==="/")f="/index.html";const fp=path.join(SITE,path.normalize(f));
 if(!fp.startsWith(SITE)||!fs.existsSync(fp)){r.writeHead(404);return r.end()}r.writeHead(200,{"content-type":types[path.extname(fp)]||"application/octet-stream"});fs.createReadStream(fp).pipe(r)});
srv.listen(0,"127.0.0.1",async()=>{let b;try{b=await pw.webkit.launch()}catch(e){console.log("WEBKIT SKIPPED (not installed)");srv.close();process.exit(0)}
 let fail=0;const ok=(c,m)=>{if(!c){fail++;console.log("FAIL",m)}};
 const ctx=await b.newContext({...pw.devices["iPhone 13"]});await ctx.route(/fonts\.|espn|workers\.dev/,r=>r.abort());
 const p=await ctx.newPage();const errs=[];p.on("pageerror",e=>errs.push(e.message));
 await p.goto(`http://127.0.0.1:${srv.address().port}/`);await p.waitForTimeout(1500);
 for(const t of ["lineups","injuries","stats","news","rumours","fixtures"]){await p.evaluate(t=>location.hash=t,t);await p.waitForTimeout(300);
  ok(await p.evaluate(t=>document.getElementById("v-"+t).innerText.length>200,t),"tab "+t+" empty")}
 ok(await p.locator(".pitch .chip").count()===11,"pitch");
 await p.locator("#setbtn").click();await p.waitForTimeout(300);
 const box=await p.locator("#pushbox").isVisible();ok(box,"alerts box hidden");
 console.log("alerts box:",box,JSON.stringify(await p.locator("#pushbox").innerText()),"PushManager:",await p.evaluate(()=>"PushManager" in window));
 ok(!errs.length,"script errors "+errs.join("; "));
 await b.close();srv.close();console.log(fail?"WEBKIT FAIL "+fail:"WEBKIT PASS");process.exit(fail?1:0)});

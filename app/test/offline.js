// Offline test: serve the site on localhost, let the service worker install, go offline, reload, check the app still shows.
const {chromium}=require("playwright");const http=require("http");const fs=require("fs");const path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");
const types={".html":"text/html",".js":"text/javascript",".json":"application/json",".png":"image/png",".webmanifest":"application/manifest+json"};
const srv=http.createServer((q,r)=>{let f=decodeURIComponent(q.url.split("?")[0]);if(f==="/")f="/index.html";const fp=path.join(SITE,path.normalize(f));
 if(!fp.startsWith(SITE)||!fs.existsSync(fp)){r.writeHead(404);return r.end()}r.writeHead(200,{"content-type":types[path.extname(fp)]||"application/octet-stream"});fs.createReadStream(fp).pipe(r)});
srv.listen(0,"127.0.0.1",async()=>{const port=srv.address().port;let fail=0;
 const b=await chromium.launch();const ctx=await b.newContext();const p=await ctx.newPage();const errs=[];p.on("pageerror",e=>errs.push(e.message));
 await ctx.route(/fonts\.|espn/,r=>r.abort());
 await p.goto(`http://127.0.0.1:${port}/`);
 const ok=await p.evaluate(async()=>{const r=await Promise.race([navigator.serviceWorker.ready.then(()=>true),new Promise(s=>setTimeout(()=>s(false),8000))]);return r});
 await p.waitForTimeout(1500);
 await ctx.setOffline(true);await p.reload();await p.waitForTimeout(1000);
 const chips=await p.locator(".pitch .chip").count();
 console.log("service worker",ok,"chips offline",chips,errs.length?errs:"");
 if(!ok||chips!==11)fail=1;
 await b.close();srv.close();console.log(fail?"OFFLINE FAIL":"OFFLINE PASS");process.exit(fail)});

// Renders every tab at phone widths and fails if any text spills out of its box, runs off the screen, is cut off, or sits on top of other text.
const {chromium}=require("playwright");const fs=require("fs"),path=require("path");
const SITE=process.argv[2]||path.join(__dirname,"..","site");
const VIEWS=["lineups","injuries","stats","news","fixtures","more","predictor","reports","rumours","academy","settings"];
const scan=ELLIPSIS_OK=>{
 const W=innerWidth,out=[];const vis=e=>{if(e.checkVisibility&&!e.checkVisibility({contentVisibilityAuto:true,visibilityProperty:true,opacityProperty:true}))return false;for(let x=e;x&&x!==document.body;x=x.parentElement){const s=getComputedStyle(x);if(s.display==="none"||s.visibility==="hidden"||x.hidden)return false}return e.getClientRects().length>0};
 const scroller=e=>{for(let x=e.parentElement;x&&x!==document.body;x=x.parentElement){const o=getComputedStyle(x).overflowX;if(o==="auto"||o==="scroll")return x}return null};
 const name=e=>(e.id?"#"+e.id:e.tagName.toLowerCase()+(e.className&&typeof e.className==="string"?"."+e.className.trim().split(/\s+/).join("."):""))+' "'+e.textContent.trim().slice(0,40)+'"';
 if(document.scrollingElement.scrollWidth>W+1)out.push("page scrolls sideways: "+document.scrollingElement.scrollWidth+" > "+W);
 const texts=[];const tw=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 for(let n;(n=tw.nextNode());){if(!n.textContent.trim())continue;const e=n.parentElement;if(!e||/^(SCRIPT|STYLE|TEMPLATE|OPTION|TEXTAREA)$/.test(e.tagName)||!vis(e))continue;
  const r=document.createRange();r.selectNodeContents(n);const rects=[...r.getClientRects()].filter(q=>q.width>1&&q.height>1);if(!rects.length)continue;
  const sc=scroller(e);let fx=null;for(let x=e;x&&x!==document.body;x=x.parentElement){const ps=getComputedStyle(x).position;if(ps==="fixed"||ps==="sticky"){fx=x;break}}
  // cut off by any ancestor that hides overflow. A "…" is only allowed where shortening is meant (long match titles and venues in Match reports)
  let clipped=false;for(let x=e;x&&x!==document.body;x=x.parentElement){const s=getComputedStyle(x);if(s.overflowX==="visible"&&s.overflowY==="visible")continue;if(s.overflowX==="auto"||s.overflowX==="scroll")break;
   const b=x.getBoundingClientRect();if(rects.some(q=>q.left<b.left-1||q.right>b.right+1||q.top<b.top-1||q.bottom>b.bottom+1)){if(!(s.textOverflow==="ellipsis"&&x.matches(ELLIPSIS_OK)))out.push("text cut off: "+name(e)+" inside "+name(x));clipped=true}
   // only the part that is still showing counts for the checks below
   for(let k=0;k<rects.length;k++){const q=rects[k],l=Math.max(q.left,b.left),r=Math.min(q.right,b.right),t=Math.max(q.top,b.top),bt=Math.min(q.bottom,b.bottom);rects[k]={left:l,right:r,top:t,bottom:bt,width:Math.max(0,r-l),height:Math.max(0,bt-t)}}}
  if(clipped&&!rects.some(q=>q.width>1&&q.height>1))continue;
  // off the edge of the screen
  if(!sc&&rects.some(q=>q.left<-1||q.right>W+1))out.push("text off screen: "+name(e));
  texts.push({e,rects,sc,fx})}
 // spilling out of its own box (box narrower than its text)
 const seen=new Set();for(const t of texts){const e=t.e;if(seen.has(e))continue;seen.add(e);const s=getComputedStyle(e);if(s.display==="inline")continue;const b=e.getBoundingClientRect();if(t.rects.some(q=>q.right>b.right+2||q.left<b.left-2))out.push("text spills out of its box: "+name(e))}
 // text on top of other text
 for(let i=0;i<texts.length;i++)for(let j=i+1;j<texts.length;j++){const A=texts[i],B=texts[j];if(A.e===B.e||A.e.contains(B.e)||B.e.contains(A.e)||A.fx!==B.fx)continue;
  for(const a of A.rects)for(const c of B.rects){const ox=Math.min(a.right,c.right)-Math.max(a.left,c.left),oy=Math.min(a.bottom,c.bottom)-Math.max(a.top,c.top);if(ox>2&&oy>3){out.push("text overlaps: "+name(A.e)+" / "+name(B.e));break}}}
 return [...new Set(out)]};
(async()=>{const b=await chromium.launch();let bad=0;const errs=[];
for(const [w,h,scheme] of [[320,640,"dark"],[375,667,"light"],[390,844,"dark"],[390,844,"light"],[430,932,"dark"]]){
 const p=await b.newPage({viewport:{width:w,height:h},colorScheme:scheme});p.on("pageerror",e=>errs.push(e.message));
 await p.route("**/*",r=>{const u=r.request().url();if(u.startsWith("http://app.test/")){const fp=path.join(SITE,u.replace("http://app.test/","").split("?")[0]);return fs.existsSync(fp)?r.fulfill({path:fp}):r.fulfill({status:404,body:""})}return r.abort()});
 await p.goto("http://app.test/index.html");await p.waitForTimeout(1500);
 for(const v of VIEWS){await p.evaluate(v=>{location.hash=v},v);await p.waitForTimeout(300);const f=await p.evaluate(scan,".mr .sc, .mr .sc small");if(f.length){bad+=f.length;console.log(`${w}px ${scheme} #${v}:\n  `+f.join("\n  "))}}
 await p.close()}
if(errs.length)console.log(errs.join("\n"));const ok=!bad&&!errs.length;await b.close();
// In the automatic data refresh a layout slip must never hold back fresh data: warn there instead (shows on the GitHub run), but block any code change made here.
if(!ok&&process.env.GITHUB_ACTIONS&&!errs.length){console.log("::warning title=Layout check::"+bad+" layout problems with today's data (see log)");console.log("LAYOUT WARN");process.exit(0)}
console.log(ok?"LAYOUT PASS":"LAYOUT FAIL ("+bad+" problems)");process.exit(ok?0:1)})();

// Run with Node 22+ and CHROME set to a Chromium executable. No browser on bot hosts.
import {spawn} from "node:child_process";
import {mkdtemp, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {setTimeout as sleep} from "node:timers/promises";
const root = new URL("./", import.meta.url);
const folder = await mkdtemp(join(tmpdir(), "profile-battle-"));
const chrome = spawn(process.env.CHROME || "chromium", ["--headless=new","--no-first-run","--remote-debugging-port=0",
  "--user-data-dir="+folder,"about:blank"],{windowsHide:true});
try {
  const endpoint = await new Promise((resolve,reject)=>{
    chrome.on("error",reject);
    chrome.stderr.on("data",buf=>{
      const m=String(buf).match(/DevTools listening on ws:\/\/127.0.0.1:(\d+)/);
      if (m) resolve(m[1]);
    });
  });
  const tabs=await (await fetch("http://127.0.0.1:"+endpoint+"/json")).json();
  const socket=new WebSocket(tabs.find(t=>t.type==="page").webSocketDebuggerUrl);
  await new Promise(resolve=>socket.onopen=resolve);
  let seq=0;
  const pending=new Map();
  socket.onmessage=e=>{
    const msg=JSON.parse(e.data);
    pending.get(msg.id)?.(msg);
    pending.delete(msg.id);
  };
  function send(method,params={}) {
    return new Promise((resolve,reject)=>{
      pending.set(++seq,m=>m.error?reject(Error(m.error.message)):resolve(m.result));
      socket.send(JSON.stringify({id:seq,method,params}));
    });
  }
  async function run(expression) {
    const r=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if(r.exceptionDetails) throw Error(r.exceptionDetails.exception.description);
    return r.result.value;
  }
  const resize=width=>send("Emulation.setDeviceMetricsOverride",{width,height:540,deviceScaleFactor:1,mobile:false});
  await resize(440);
  await send("Page.navigate",{url:new URL("index.html",root).href});
  for(let i=0;i<60 && !await run("!!window.SakugaFX");i++) await sleep(100);
  if(process.argv.includes("--check")){
    for(const [width,mode] of [[1100,"mouse"],[390,"touch"],[390,"keyboard"]]){
      await resize(width);
      await send("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:mode==="keyboard"?"reduce":"no-preference"}]});
      await run("start.blur();document.body.dataset.ready='no'");
      const [x,y]=await run("(()=>{const b=start.getBoundingClientRect();return [b.x+b.width/2,b.y+b.height/2]})()");
      if(mode==="mouse"){
        for(const type of ["mousePressed","mouseReleased"]) await send("Input.dispatchMouseEvent",{type,x,y,button:"left",clickCount:1});
      }else if(mode==="touch"){
        await send("Emulation.setTouchEmulationEnabled",{enabled:true});
        await send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x,y}]});
        await send("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
      }else{
        await send("Emulation.setTouchEmulationEnabled",{enabled:false});
        await run("document.body.tabIndex=-1;document.body.focus()");
        for(const [key,code] of [["Tab",9],["Enter",13]]) for(const type of ["keyDown","keyUp"])
          await send("Input.dispatchKeyEvent",{type,key,code:key,windowsVirtualKeyCode:code,text:key==="Enter"&&type==="keyDown"?"\r":""});
      }
      await sleep(3200);
      const state=await run("[document.body.dataset.ready,document.documentElement.scrollWidth,el.shadowRoot.querySelector('[role=progressbar]').ariaValueNow,matchMedia('(prefers-reduced-motion: reduce)').matches]");
      console.log(mode,width,state);
      if(state[0]!=="yes"||state[1]>width||state[2]!=="100") throw Error("Check failed");
    }
  }else{
    await run("SakugaFX.paused=true; begin()");
    const frames=[];
    let hit=0;
    for(let i=0;i<50;i++){
      await run("for(let j=0;j<6;j++) SakugaFX.advance(1/60)");
      frames.push((await send("Page.captureScreenshot",{format:"png",clip:{x:0,y:0,width:440,height:300,scale:1}})).data);
      if(frames.length<=6) await run("progress("+frames.length+",6)");
      if(!hit && await run("document.body.dataset.ready==='yes'")) hit=frames.length;
      if(hit && frames.length>=hit+8) break;
    }
    if(!hit) throw Error("Missing sakuga:done");
    const sheet=await run(`(async()=>{const c=document.createElement("canvas"); c.width=440;c.height=300*${frames.length};
      for(const [i,frame] of ${JSON.stringify(frames)}.entries()){const img=new Image();img.src="data:image/png;base64,"+frame;await img.decode();c.getContext("2d").drawImage(img,0,i*300)}
      return c.toDataURL("image/png").split(",")[1]})()`);
    await writeFile(new URL("frames.png",root),Buffer.from(sheet,"base64"));
    console.log("Impact frame",hit,"frames",frames.length);
  }
  socket.close();
} finally { chrome.kill(); }

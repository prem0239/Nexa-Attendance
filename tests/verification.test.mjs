// Exercise the camera component with simulated browser media. No camera is opened.
import {test} from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import vm from "node:vm";

const js = await readFile(new URL("../src/ui/verification.js",import.meta.url),"utf8");
const token = "NEXA3:" + "A".repeat(32);

function setup(mode, location=false) {
  let shots=0, stopped=0, requests=0, positionRequests=0;
  const timers = new Map();
  const elements = Object.fromEntries([".start",".capture",".swap",".prompt","video",".note"].map(x=>[x,{}]));
  Object.assign(elements.video,{style:{},videoWidth:960,videoHeight:720,play:async()=>{}});
  let event;
  const nav = {
    mediaDevices: {getUserMedia:async({audio}) => {
      assert.equal(audio,false); requests++;
      return {getTracks:()=>[{stop:()=>stopped++}]};
    }},
    geolocation: {getCurrentPosition:success=>{
      positionRequests++;
      success({coords:{latitude:22,longitude:72,accuracy:5},timestamp:Date.now()});
    }}
  };
  const document = {
    createElement:()=>({getContext:()=>({drawImage:()=>{}}),toDataURL:()=>"frame"+(++shots)}),
    addEventListener:()=>{},removeEventListener:()=>{}
  };
  const stage = {document,navigator:nav,window:{},
    setTimeout:(func,ms)=>{timers.set(func,ms);return func;},clearTimeout:key=>timers.delete(key)};
  const render = vm.runInNewContext(js.replace("export default function","(function")+"\n)",stage);
  const release = render({parentElement:{querySelector:k=>elements[k]},
    data:{mode,location,prompts:["Center","Turn","Open","Center"]},
    setTriggerValue:(name,val)=>{assert.equal(name,"capture"); event=val;}});
  return {elements,nav,stage,release,start:()=>elements[".start"].onclick(),
    tick:()=>{const fn=timers.keys().next().value;timers.delete(fn);fn();},
    counts:()=>[requests,shots,stopped,positionRequests],result:()=>event};
}

test("Motion starts on click, captures four frames and closes the camera",async()=>{
  const t = setup("motion");
  assert.deepEqual(t.counts(),[0,0,0,0]);
  await t.start();
  for(const prompt of ["Center","Turn","Open","Center"]) {
    assert.equal(t.elements[".prompt"].textContent,prompt);
    t.tick();
  }
  assert.deepEqual(Array.from(t.result().frames),["frame1","frame2","frame3","frame4"]);
  assert.deepEqual(t.counts(),[1,4,1,0]);
  t.release();
  assert.equal(t.counts()[2],1);
});
test("Dismissal stops the camera before any result is submitted",async()=>{
  const t=setup("motion");
  await t.start(); t.tick(); t.release();
  assert.deepEqual(t.counts(),[1,1,1,0]);
  assert.equal(t.result(),undefined);
});
test("Manual scan captures one frame with no location when the class opts out",async()=>{
  const t=setup("qr"); await t.start(); t.elements[".capture"].onclick();
  assert.equal(t.result().frame,"frame1");
  assert.equal(t.result().location,null);
  assert.deepEqual(t.counts(),[1,1,1,0]);
});
test("A native QR reader reports only the attendance token",async()=>{
  const t=setup("qr",true);
  t.stage.window.BarcodeDetector=t.stage.BarcodeDetector=class {
    async detect(){return [{rawValue:"https://example.test/?join_code=A"},{rawValue:token}];}
  };
  await t.start(); await new Promise(resolve=>setImmediate(resolve));
  assert.equal(t.result().code, token);
  assert.equal(t.result().location.lat,22);
  assert.deepEqual(t.counts(),[1,0,1,1]);
});
test("Location and camera denial do not produce a check-in",async()=>{
  const t=setup("qr",true);
  t.nav.geolocation.getCurrentPosition=(_,failure)=>failure(new Error());
  await t.start(); assert.equal(t.result(),undefined);
  assert.equal(t.counts()[0],0);
  const f=setup("motion");
  f.nav.mediaDevices.getUserMedia=async()=>{throw new Error();};
  await f.start(); assert.equal(f.result(),undefined);
  assert.match(f.elements[".note"].textContent,/Camera unavailable/);
});
test("Teacher reads the device location once without opening a camera",async()=>{
  const t=setup("location");
  await t.start();
  assert.deepEqual(t.counts(),[0,0,0,1]);
  assert.equal(t.result().location.accuracy,5);
});
test("Help reports browser capabilities without requesting permissions",()=>{
  const t=setup("support");
  assert.match(t.elements[".note"].textContent,/Camera available/);
  assert.deepEqual(t.counts(),[0,0,0,0]);
});

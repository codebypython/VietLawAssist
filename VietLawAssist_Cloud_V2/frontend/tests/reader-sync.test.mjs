import {test} from "node:test";
import assert from "node:assert/strict";
import { readerApi, parseRecord, reconcile, ReaderQueue } from "../src/api/reader.ts";
import { readProgress, reviseProgress } from "../src/context/study.ts";

const edition="a".repeat(64), session="tab-signature";
const allowed=new Set(["1","2","preface","3.1"]);
const entry={id:"1",pdf:12,marks:["1"],notes:{"1":"Đầu tiên"}};
const record=(progress=entry,revision=1)=>({progress,revision,edition});
const update=(note,id="1")=>reviseProgress(entry,{id,pdf:25,note});
const conflict=()=>Object.assign(new Error(),{status:409});

test("only a matching edition, integral revision and valid student data may be used",()=>{
  assert.deepEqual(parseRecord(record(null,0),edition,allowed),record(null,0));
  assert.deepEqual(parseRecord(record(),edition,allowed),record());
  for(const data of [null,{},record(null,-1),record(entry,1.2),{...record(),edition:"wrong"},
    ...[{marks:["1","1"]},{marks:["4"]},{pdf:299},{notes:[]},{id:"a"},
    {notes:{"2":"x".repeat(4001)}},{notes:{"wrong":"a"}},{notes:{"2":3}}].map(x=>record({...entry,...x}))])
    assert.throws(()=>parseRecord(data,edition,allowed));
});

test("same-origin GET and PUT are tied to the original shell and never upload document data",async t=>{
  const calls=[];
  t.mock.method(globalThis,"fetch",async (url,init)=>{
    calls.push([url,init]);
    return Response.json(init.method==="PUT"?record(entry,2):record(),{headers:{"X-Reader-Session":session}});
  });
  const api=readerApi(edition,session,allowed);
  assert.deepEqual(await api.read(),record());
  assert.deepEqual(await api.write(1,{...entry,filename:"private.pdf",bytes:[1]}),record(entry,2));
  for (const [url,init] of calls){
    assert.equal(url,"/api/v1/reader");
    assert.equal(init.mode,"same-origin");
    assert.equal(init.cache,"no-store");
    assert.equal(init.redirect,"error");
    assert.equal(new Headers(init.headers).get("X-Reader-Session"),session);
  }
  const sent=calls[1][1];
  assert.equal(new Headers(sent.headers).get("Content-Type"),"application/json");
  assert.deepEqual(JSON.parse(sent.body),record());
  assert.equal(calls.length,2);
});

test("stale responses and silent truncation cannot acknowledge a save",async t=>{
  const api=readerApi(edition,session,allowed);
  const replies=[record(),record({...entry,notes:{}},2)];
  t.mock.method(globalThis,"fetch",async()=>Response.json(replies.shift(),{headers:{"X-Reader-Session":session}}));
  await assert.rejects(api.write(1,entry));
  await assert.rejects(api.write(1,entry));
});

test("disjoint note changes, deletion and bookmark changes merge without restoring removed data",()=>{
  const local={...update("Mới","2"),marks:["1","2"]};
  const other={...entry,marks:["3.1"],notes:{"3.1":"Ngoài"}};
  const merged=reconcile(entry,local,other);
  assert.deepEqual(merged.notes,{"2":"Mới","3.1":"Ngoài"});
  assert.deepEqual(merged.marks.sort(),["2","3.1"]);
  assert.equal(merged.id,"2");
  assert.equal(reconcile(entry,update("Trái"),update("Phải")),null);
  assert.equal(reconcile(entry,update("Mới"),null),null);
});

test("rapid edits while saving serialize and flush the last keystroke",async()=>{
  const calls=[];
  let release;
  const queue=new ReaderQueue(record(),{write:async(rev,p)=>{
    calls.push([rev,p.notes["1"]]);
    if(calls.length===1) await new Promise(ok=>release=ok);
    return record(p,rev+1);
  }},()=>{});
  queue.change(update("b"));
  const first=queue.flush();
  queue.change(update("ba"));
  queue.change(update("bài cuối"));
  const second=queue.flush();
  assert.equal(calls.length,1);
  release();
  assert.deepEqual(await Promise.all([first,second]),[true,true]);
  assert.deepEqual(calls,[[1,"b"],[2,"bài cuối"]]);
  assert.equal(queue.dirty,false);
});

test("409 reads the latest revision and applies independent edits exactly once",async()=>{
  const calls=[];
  const queue=new ReaderQueue(record(),{read:async()=>record(update("Từ tab khác","2"),2),
    write:async(rev,p)=>{calls.push(rev);if(rev===1) throw conflict();return record(p,rev+1);}},()=>{});
  queue.change(update("Tab này"));
  assert.equal(await queue.flush(),true);
  assert.deepEqual(queue.value.notes,{"1":"Tab này","2":"Từ tab khác"});
  assert.deepEqual(calls,[1,2]);
});

test("conflicting note, remote reset or repeated busy responses never cause a blind overwrite",async()=>{
  for (const other of [record(update("Tab kia"),2),record(null,2),record()]){
    let calls=0;
    const queue=new ReaderQueue(record(),{read:async()=>other,
      write:async()=>{calls++;throw conflict()}},()=>{});
    queue.change(update("Giữ nháp"));
    assert.equal(await queue.flush(),false);
    assert.equal(queue.value.notes["1"],"Giữ nháp");
    assert.equal(queue.dirty,true);
    assert.ok(calls<=3);
    if(other.revision===2) assert.equal(calls,1);
  }
});

test("failed writes retain the draft and can be retried",async()=>{
  let attempts=0;
  const queue=new ReaderQueue(record(),{write:async(rev,p)=>{
    if(++attempts===1) throw new TypeError("offline");
    return record(p,rev+1);
  }},()=>{});
  queue.change(update("mất mạng"));
  assert.equal(await queue.flush(),false);
  assert.equal(queue.dirty,true);
  assert.equal(await queue.flush(),true);
  assert.equal(queue.dirty,false);
  assert.equal(attempts,2);
});
test("a changed session cannot supply the contents of another account",async t=>{
  t.mock.method(globalThis,"fetch",async()=>Response.json(record(),{headers:{"X-Reader-Session":"another"}}));
  await assert.rejects(readerApi(edition,session,allowed).read(),{status:403});
});
test("503 after a committed save checks GET before retrying",async()=>{
  let writes=0;
  const queue=new ReaderQueue(record(),{write:async()=>{writes++;throw Object.assign(Error(),{status:503})},
    read:async()=>record(update("ok"),2)},()=>{});
  queue.change(update("ok"));
  assert.equal(await queue.flush(),true);
  assert.equal(writes,1);
});
test("reject a body over 128 KiB before sending a single byte",async t=>{
  const notes=Object.fromEntries(Array.from({length:20},(_,i)=>[String(i),"ữ".repeat(4000)]));
  const mock=t.mock.method(globalThis,"fetch",async()=>Response.json({}));
  await assert.rejects(readerApi(edition,session,new Set(Object.keys(notes))).write(1,{...entry,notes}),{status:413});
  assert.equal(mock.mock.callCount(),0);
});

const fs=require('node:fs');
const base='http://127.0.0.1:18012';
const out=process.env.VIETLAW_AUDIT_DIR;
const rows=JSON.parse(fs.readFileSync('VietLawAssist_Cloud_V2/contracts/holdout_v2.json','utf8')).items;
const selected=rows.filter((r,i)=>rows.findIndex(x=>x.mode===r.mode)===i);
const seventh=rows.find(r=>r.expect_abstain);
const probes=[...selected,seventh];
async function ask(row) {
 const started=performance.now(); let first=null, firstEvent=null, answer='', events=[], payloads={}; let errors=[],status=null;
 try {
  const r=await fetch(base+'/api/v1/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:row.question,stream:true}),signal:AbortSignal.timeout(155000)});status=r.status;
  if (!r.ok) throw Error(await r.text());
  const reader=r.body.pipeThrough(new TextDecoderStream()).getReader();let buf='';
  for(;;) {
    const {value,done}=await reader.read();if(done)break;
    buf+=value;
    while(buf.includes('\n')) {
     const i=buf.indexOf('\n');const line=buf.slice(0,i).trimEnd();buf=buf.slice(i+1);
     if(!line.startsWith('data: '))continue;
     let e;try{e=JSON.parse(line.slice(6));}catch{continue;}
     if(firstEvent===null)firstEvent=Math.round(performance.now()-started);
     if(!events.includes(e.type))events.push(e.type);
     if(e.type==='answer') {if(first===null)first=Math.round(performance.now()-started);answer+=e.content||'';}
     if(e.type==='error') errors.push(e);
     if(['telemetry','provenance','symbolic_anchor','done'].includes(e.type))payloads[e.type]=e.data||e;
    }
  }
 }catch(e){errors.push(String(e));}
 const record={id:row.id,mode:row.mode,question:row.question,expectAbstain:row.expect_abstain,status,firstEventMs:firstEvent,firstAnswerMs:first,totalMs:Math.round(performance.now()-started),events,errors,answer,payloads};
 fs.appendFileSync(out+'/cloud-sse.jsonl',JSON.stringify(record)+'\n');
 console.log(record.id,status,first,record.totalMs,events.join(','),errors.length,answer.length);
}
(async()=>{for(const row of [seventh,...selected])await ask(row);})().catch(e=>{console.error(e);process.exitCode=1});

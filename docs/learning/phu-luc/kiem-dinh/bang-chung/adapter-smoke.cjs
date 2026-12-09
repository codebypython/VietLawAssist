const fs=require('node:fs');
const root=process.env.VIETLAW_AUDIT_DIR;
const ask=async(row)=>{
 const t=performance.now();
 const r=await fetch('http://127.0.0.1:18088/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json'},signal:AbortSignal.timeout(85000),body:JSON.stringify({model:'audit-7b-legacy',messages:[{role:'user',content:row.query}],temperature:0,max_tokens:240,seed:42})});
 const d=await r.json();
 return {id:row.id,mode:row.mode,query:row.query,http:r.status,ms:Math.round(performance.now()-t),finish:d.choices?.[0]?.finish_reason,answer:d.choices?.[0]?.message?.content,usage:d.usage,error:d.error};
}
(async()=>{
 for (const row of fs.readFileSync(root+'/base-smoke.jsonl','utf8').trim().split('\n').map(JSON.parse)) {
   const item=await ask(row);fs.appendFileSync(root+'/legacy-smoke.jsonl',JSON.stringify(item)+'\n');
   console.log(item.id,item.http,item.ms,item.finish);
 }
})().catch(e=>{console.error(e);process.exitCode=1})

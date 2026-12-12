import {test} from "node:test"
import assert from "node:assert/strict"
import {restore, currentKey, previousKey, publicTurn, priorHistory} from "../src/context/history.ts"
const old = JSON.stringify([{id:'sess_demo',title:'Gốc',messages:[{id:'welcome',role:'assistant'},{id:'a',role:'user',content:'câu hỏi'},{id:'b',role:'assistant',think:'PRIVATE',answer:'<think>PRIVATE</think>đáp',telemetry:{turn_id:4,endpoint:'PRIVATE',guardrail:'PRIVATE'}}]}])
test('migrate prior history without internal reasoning or telemetry',()=>{
 const {sessions} = restore(k=>k===previousKey?old:null)
 assert.equal(sessions[0].serverId,'sess_demo')
 assert.equal(sessions[0].turns[0].answer,'đáp')
 assert.ok(!JSON.stringify(sessions).includes("PRIVATE"))
 assert.deepEqual(priorHistory(sessions[0]),[{role:'user',content:'câu hỏi'},{role:'assistant',content:'đáp'}])
})
test('invalid storage never overwrites original',()=>{
 for (const input of ['{','[]','[{}]','{"sessions":[{"id":"1"}]}']) assert.ok(restore(()=>input).locked)
 assert.ok(restore(()=>{throw Error()}).locked)
})
test('recover interrupted turns without re-sending',()=>{
 const {sessions} = restore(()=>null)
 sessions[0].turns=[{id:'new',query:'q',state:'waiting',mode:'AUTO',action:'auto'}]
 const data = JSON.stringify({sessions,activeId:sessions[0].id})
 const recovered = restore(k=>k===currentKey?data:null).sessions[0]
 assert.equal(recovered.turns[0].state,'failed')
 assert.equal(recovered.draft,'q')
 assert.deepEqual(priorHistory(recovered),[])
})
test('public fields only and no incomplete reasoning',()=>{
 const t=publicTurn({id:'a',query:'b',answer:'Nội dung<think>PRIVATE',state:'done',anchor:{status:'CONDITIONAL',debug:'PRIVATE'},provenance:{statutory_hits:[{title:'Đề',prompt:'PRIVATE'}]},telemetry:{rejected_draft_audits:['PRIVATE']}})
 assert.equal(t.answer,'Nội dung')
 assert.ok(!JSON.stringify(t).includes('PRIVATE'))
})

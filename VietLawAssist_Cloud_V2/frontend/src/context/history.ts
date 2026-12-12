import type { CaseAction, ChatResult, Hit, SymbolicAnchor, Provenance, Telemetry } from "../api/types"

export const previousKey = "vietlaw_cloud_v2_sessions"
export const currentKey = previousKey + "_v3" + (typeof __MOCK__ !== "undefined" && __MOCK__ ? "_mock" : "")
export type Turn = {
  id:string; query:string; mode:string; action:CaseAction
  state:"waiting"|"failed"|"done"; notice?:string; expired?:boolean
  answer?:string; anchor?:SymbolicAnchor; provenance?:Provenance; telemetry?:Telemetry
  rating?:1|-1; sessionId?:string
}
export type Session = {
  id:string; serverId?:string; title:string; pinned:boolean; custom:boolean
  draft:string; mode:string; action:CaseAction; turns:Turn[]
}
export function titleFrom(text:string){
  const short=text.trim().replace(/\s+/g," ")
  return short.length>56?short.slice(0,55).replace(/\s+\S*$/,"")+"…":short
}
export function fresh(draft=""):Session {
  return {id:crypto.randomUUID(),title:draft?"Nháp · "+titleFrom(draft):"Bài mới",draft,mode:"AUTO",action:"auto",pinned:false,custom:false,turns:[]}
}
const string = (v:unknown) => typeof v==="string" ? v : undefined
const list = (v:unknown) => Array.isArray(v)?v.filter((x):x is string=>typeof x==="string"):[]
const number = (v:unknown) => typeof v==="number" && Number.isFinite(v)?v:undefined
const action = (v:unknown):CaseAction => v==="continue" || v==="new"?v:"auto"
function hits(raw?:Hit[]) {
  return Array.isArray(raw)?raw.filter(Boolean).map(h=>({
    doc_id:string(h.doc_id),doc_type:string(h.doc_type),article_id:string(h.article_id),
    article_number:number(h.article_number),law_code:string(h.law_code),law_name:string(h.law_name),
    chapter:string(h.chapter),title:string(h.title),content:string(h.content),deprecation_warning:string(h.deprecation_warning)
  })):[]
}
function table(raw:unknown) {
  if (!Array.isArray(raw)) return []
  return raw.filter(row=>row && typeof row==="object").map(row=>Object.fromEntries(
    Object.entries(row).filter(([key,value])=>!/think|secret|prompt|trace|debug|endpoint|api_key|token|draft|internal|reasoning/i.test(key)
      && (value===null || ["string","number","boolean"].includes(typeof value)))
  ))
}
function proof(a?:SymbolicAnchor) {
  if (!a || typeof a!=="object") return
  return {mode:string(a.mode),status:string(a.status),verdict:string(a.verdict),
    structured_table:table(a.structured_table),assumptions:list(a.assumptions),citations:list(a.citations),
    scenarios:Array.isArray(a.scenarios)?a.scenarios.filter(Boolean).map(s=>({condition:string(s.condition)??"",structured_table:table(s.structured_table)})):[]}
}
export function publicTurn(t:Turn):Turn {
  const m=t.telemetry
  const p=m?.final_provenance ?? t.provenance
  return {id:t.id,query:t.query,mode:string(t.mode) || "AUTO",state:t.state,action:action(t.action),
    notice:string(t.notice),expired:t.expired===true,sessionId:string(t.sessionId),
    rating:t.rating===1 || t.rating===-1?t.rating:undefined,
    answer:string(t.answer)?.replace(/(?:<\{?think>|\{think>)[\s\S]*?(?:<\/\{?think>|$)/gi,""),
    anchor:proof(p?.symbolic_proof ?? t.anchor),
    telemetry:m && {mode:string(m.mode),turn_id:number(m.turn_id),outcome:string(m.outcome),total_ms:number(m.total_ms),
      answer_source:string(m.answer_source),extraction_missing_fields:list(m.extraction_missing_fields)},
    provenance:p && {session_id:string(p.session_id),mode:string(p.mode),answer_source:string(p.answer_source),
      statutory_hits:hits(p.statutory_hits),textbook_hits:hits(p.textbook_hits),expanded_evidence:hits(p.expanded_evidence),
      extraction_missing_fields:list(p.extraction_missing_fields),abstain:{should_abstain:p.abstain?.should_abstain===true},
      verified_parts:{source_ids:list(p.verified_parts?.source_ids),symbolic_calculation:string(p.verified_parts?.symbolic_calculation)}}}
}
export function finishTurn(t:Turn,result:ChatResult):Turn {
  const failed=result.error || ["error","truncated","empty"].includes(result.telemetry.outcome??"") || !result.answer.trim()
  return publicTurn({...t,...result,state:failed?"failed":"done",notice:failed?"Máy chủ chưa trả được lời giải hoàn chỉnh.":undefined})
}
export function priorHistory(session:Session) {
  return session.turns.filter(t=>t.state==="done" && t.answer && t.telemetry?.outcome!=="fallback")
    .slice(-4).flatMap(t=>[{role:"user",content:t.query},{role:"assistant",content:t.answer!}])
}
function check(value:unknown):asserts value {
  if(!value) throw new Error("invalid session")
}
type OldMessage = {id:string;role:string;content?:string;answer?:string;isStreaming?:boolean;telemetry?:Telemetry;provenance?:Provenance;symbolicAnchor?:SymbolicAnchor;feedbackSubmitted?:1|-1}
function migrate(messages:OldMessage[],sid:string) {
  const turns:Turn[]=[]
  for(const m of messages){
    if(m.id==="welcome") continue
    if(m.role==="user"){
      check(typeof m.content==="string")
      turns.push({id:m.id,query:m.content,state:"waiting",mode:"AUTO",action:"auto"})
    } else {
      check(m.role==="assistant")
      const last=turns[turns.length-1]
      const t=last?.state==="waiting"?last:{id:m.id,query:"",state:"waiting" as const,mode:"AUTO",action:"auto" as const}
      if(last!==t) turns.push(t)
      Object.assign(t,{id:m.id,sessionId:sid,answer:m.answer,telemetry:m.telemetry,provenance:m.provenance,
        anchor:m.symbolicAnchor,rating:m.feedbackSubmitted,state:m.isStreaming || !m.answer?"waiting":"done"})
    }
  }
  return turns
}
export function restore(read:(key:string)=>string|null) {
  const fallback=fresh()
  const initial={sessions:[fallback],activeId:fallback.id,locked:false}
  try {
    const raw=read(currentKey)
    const legacy=raw===null && currentKey.endsWith("_v3")?read(previousKey):null
    if (raw===null && legacy===null) return initial
    const data=JSON.parse(raw??legacy!)
    const rows=legacy!==null?data:data.sessions
    check(Array.isArray(rows) && rows.length)
    const ids=new Set<string>()
    const sessions:Session[]=rows.map(s=>{
      check(string(s.id) && !ids.has(s.id) && string(s.title))
      ids.add(s.id)
      const turns:Turn[]=legacy!==null?migrate(s.messages,s.id):s.turns
      check(Array.isArray(turns))
      let draft=string(s.draft)??""
      const clean=turns.map(t=>{
        check(string(t.id) && typeof t.query==="string" && ["done","waiting","failed"].includes(t.state))
        if(t.state==="waiting"){
          draft ||= t.query
          return publicTurn({...t,state:"failed",notice:"Lượt bị gián đoạn. Máy chủ có thể đã lưu câu hỏi."})
        }
        check(t.state!=="done" || typeof t.answer==="string")
        return publicTurn(t)
      })
      return {id:s.id,title:s.title,custom:Boolean(s.custom??s.isCustomTitle),pinned:!!s.pinned,
        mode:string(s.mode) || "AUTO",action:action(s.action),draft,turns:clean,
        serverId:legacy!==null?s.id:string(s.serverId)}
    })
    return {sessions,activeId:ids.has(data.activeId)?data.activeId:sessions[0].id,locked:false}
  } catch {
    return {...initial,locked:true}
  }
}

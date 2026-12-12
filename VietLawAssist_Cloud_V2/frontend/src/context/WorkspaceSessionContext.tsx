import {createContext, useContext, useEffect, useRef, useState, type ReactNode} from "react"
import {apiClient, describeError} from "@/api/client"
import {issueSession,forgetSession} from "@/api/session"
import type {ApiError} from "@/api/types"
import {currentKey, finishTurn, fresh, priorHistory, restore, type Session, type Turn} from "./history"

function useNotebook() {
  const [initial]=useState(()=>restore(key=>localStorage.getItem(key)))
  const [sessions,setSessions]=useState(initial.sessions)
  const [activeId,select]=useState(initial.activeId)
  const active=sessions.find(s=>s.id===activeId)??sessions[0]
  const [warning,warn]=useState(initial.locked?"Không đọc được lịch sử. Bản cũ được giữ nguyên, bài mới chỉ lưu trong tab.":"")
  const [retrySave,save]=useState(0)
  const [features,setFeatures]=useState<{session_status?:boolean;inheritance_follow_up?:boolean}>({})
  useEffect(()=>{
    let current=true
    apiClient.getHealth().then(r=>{if(current)setFeatures(r.features??{})}).catch(()=>{})
    return ()=>{current=false}
  },[])
  const requests=useRef(new Map<string,AbortController>())
  const deleting=useRef(new Set<string>())
  const feedback=useRef(new Set<string>())
  useEffect(()=>{
    if(initial.locked) return
    try {
      localStorage.setItem(currentKey,JSON.stringify({sessions,activeId}))
      warn("")
    } catch {warn("Bộ nhớ trình duyệt đầy hoặc bị chặn. Hãy xuất bài trước khi đóng tab.")}
  },[sessions,activeId,retrySave,initial])
  useEffect(()=>()=>requests.current.forEach(ctrl=>ctrl.abort()),[])

  function update(id:string,change:(s:Session)=>Session){
    setSessions(all=>all.map(s=>s.id===id?change(s):s))
  }
  function patch(fields:Partial<Session>,id=active.id){
    update(id,s=>({...s,...fields}))
  }
  function create(draft=""){
    const next=fresh(draft)
    setSessions(list=>[next,...list])
    select(next.id)
  }
  async function remove(s:Session, localOnly:boolean) {
    if(requests.current.has(s.id) || deleting.current.has(s.id)) throw Error("Hãy đợi hoặc ngắt lượt đang nhận.")
    deleting.current.add(s.id)
    try {
      if (s.serverId && !localOnly) {
        const result=await apiClient.clearSession(s.serverId)
        if(result.session_id!==s.serverId || result.deleted!==true) throw Error("Máy chủ chưa xác nhận xóa. Phiên có thể đã hết hạn.")
      }
      if(s.serverId)forgetSession(s.serverId)
      const rest=sessions.filter(item=>item.id!==s.id)
      const next=rest[0]??fresh()
      setSessions(list=>list.length===1?[next]:list.filter(item=>item.id!==s.id))
      if(s.id===active.id) select(next.id)
    } finally {deleting.current.delete(s.id)}
  }
  function changeTurn(id:string,tid:string,fields:Partial<Turn>){
    update(id,s=>({...s,turns:s.turns.map(t=>t.id===tid?{...t,...fields}:t)}))
  }
  async function submit(retry?:Turn) {
    const {id,serverId,mode,action,draft}=active
    const query=(retry?.query??draft).trim()
    if (!query || requests.current.has(id) || deleting.current.has(id)) return
    const ctrl=new AbortController()
    requests.current.set(id,ctrl)
    const turn:Turn={id:crypto.randomUUID(),query,state:"waiting",mode:retry?.mode??mode,action:retry?.action??action,notice:"Đang gửi đề"}
    update(id,s=>({...s,turns:[...s.turns,turn],draft:retry && s.draft!==query?s.draft:"",action:"auto",
      title:s.turns.length || s.custom?s.title:query.replace(/\s+/g," ").slice(0,58)}))
    try {
      const issued=serverId?undefined:await issueSession(features.session_status===true)
      if(issued)patch({serverId:issued.id},id)
      const result=await apiClient.streamChat({
        query,sessionId:serverId??issued?.id??null,messages:priorHistory(active),archetypeMode:turn.mode,inheritanceCaseAction:turn.action,
        signal:ctrl.signal,onSession:serverId=>patch({serverId},id),
        onStage:notice=>changeTurn(id,turn.id,{notice})
      })
      ctrl.signal.throwIfAborted()
      const done=finishTurn(turn,result)
      changeTurn(id,turn.id,done)
      if(done.state==="failed") update(id,s=>({...s,draft:s.draft||query}))
    } catch(e){
      const expired=[404,410].includes((e as ApiError)?.status??0)
      const notice=ctrl.signal.aborted?"Đã ngắt nhận trên trình duyệt. Máy chủ có thể vẫn xử lý.":describeError(e)
      changeTurn(id,turn.id,{state:"failed",expired,notice})
      update(id,s=>({...s,draft:s.draft||query}))
    } finally {requests.current.delete(id)}
  }
  async function rate(t:Turn,rating:1|-1,note?:string){
    if(t.rating || feedback.current.has(t.id)) return
    feedback.current.add(t.id)
    try {
      const result=await apiClient.submitFeedback({query:t.query,rating,session_id:t.sessionId,turn_id:t.telemetry?.turn_id,
        mode:t.telemetry?.mode??t.provenance?.mode??t.mode,correction_note:note||undefined})
      if(result.status!=="recorded") throw Error("Chưa xác nhận phản hồi.")
      changeTurn(active.id,t.id,{rating})
    } finally {feedback.current.delete(t.id)}
  }
  function download(){
    const link=document.createElement("a")
    link.href=URL.createObjectURL(new Blob([JSON.stringify(active,null,2)],{type:"application/json"}))
    link.download="VietLaw-"+new Date().toISOString().slice(0,10)+".json"
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),1000)
  }
  return {active,features,sessions,select,create,remove,patch,submit,rate,download,warning,
    retrySave:initial.locked?undefined:()=>save(n=>n+1),
    stop:()=>requests.current.get(active.id)?.abort()}
}
const Context=createContext<ReturnType<typeof useNotebook>|null>(null)
export function WorkspaceSessionProvider({children}:{children:ReactNode}){
  const value=useNotebook()
  return <Context.Provider value={value}>{children}</Context.Provider>
}
export function useWorkspaceSessions(){return useContext(Context)!}

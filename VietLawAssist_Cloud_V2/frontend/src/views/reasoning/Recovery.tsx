import {useState} from "react"
import {hasProof,checkSession} from "@/api/session"

export function Recovery({id,known}:{id:string;known?:number}){
  const [text,set]=useState("")
  const [busy,wait]=useState(false)
  if(!hasProof(id))return null
  async function check(){
    wait(true)
    try {
      const r=await checkSession(id)
      if(r?.pending)set("Máy chủ vẫn đang xử lý. Hãy chờ trước khi gửi lại.")
      else if(r?.state==="interrupted")set("Máy chủ đã lưu câu hỏi nhưng lượt trả lời bị gián đoạn.")
      else if(r?.state==="missing")set("Máy chủ không còn phiên này. Bạn có thể mở bài mới.")
      else if(r?.state==="complete" && Number.isInteger(r.last_turn_id)){
        set((r.last_turn_id??0)>(known??0)?"Máy chủ đã lưu phản hồi mới. Gửi lại có thể tạo lượt trùng.":"Chưa thấy phản hồi mới trên máy chủ.")
      } else set("Chưa xác nhận được trạng thái lượt.")
    } catch {set("Không đọc được trạng thái. Kiểm tra lịch sử trước khi gửi lại.")}
    finally {wait(false)}
  }
  return <><button className="quiet" disabled={busy} onClick={check}>{busy?"Đang kiểm tra…":"Kiểm tra lượt trên máy chủ"}</button><p role="status">{text}</p></>
}

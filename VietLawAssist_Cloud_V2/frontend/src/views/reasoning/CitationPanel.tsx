import {BookOpen,ChevronRight,Landmark} from "lucide-react"
import type {Provenance,StatuteRequest} from "@/api/types"

export type OpenSource=(req:StatuteRequest)=>void
export function CitationPanel({p,open}:{p?:Provenance;open:OpenSource}){
  const hits=[...p?.statutory_hits??[],...p?.expanded_evidence??[],...p?.textbook_hits??[]]
  const verified=p?.verified_parts?.source_ids??[]
  if(!hits.length && !verified.length) return <p className="sub">Chưa có văn bản đi kèm lời đáp.</p>
  return <section className="sources">
    <h3>Nguồn và căn cứ</h3>
    {hits.map((h,i)=>{
      const id=h.article_id||h.doc_id
      const article=h.doc_type==="article" && id
      const checked=article && verified.includes(id!)
      const content=<><span className="source-icon">{article?<Landmark/>:<BookOpen/>}</span>
        <span className="source-main"><strong>{[h.law_name||h.law_code,h.article_number && "Điều "+h.article_number,h.title||h.chapter||id].filter(Boolean).join(" · ")}</strong>
        <span className={checked?"good":"sub"}>{checked?"Trích dẫn đã đối soát":"Tài liệu tham khảo"}</span>
        {h.deprecation_warning && <span className="caution">{h.deprecation_warning}</span>}</span></>
      return article?<button className="source-row" key={i} onClick={()=>open({articleId:id})}>{content}<ChevronRight/></button>:
        <details key={i}><summary>{content}</summary><p className="prose-text">{h.content||"Chưa có trích đoạn."}</p></details>
    })}
    {verified.filter(id=>!hits.some(h=>(h.article_id||h.doc_id)===id)).map(id=><button key={id} className="source-row" onClick={()=>open({articleId:id})}><Landmark/>Trích dẫn đã đối soát · {id}<ChevronRight/></button>)}
  </section>
}

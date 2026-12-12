import { useEffect } from "react";
import { apiClient } from "@/api/client";
import { useResource } from "./useResource";

export default function SystemTelemetryOps({ setReady }: { setReady: (v: boolean) => void }) {
  const { data, status, refresh } = useResource(apiClient.getHealthReady);
  const model = useResource(apiClient.getModelStatus);
  useEffect(() => {
    if (data) setReady(data.ready === true);
  }, [data, setReady]);
  return (
    <div className="library">
      <h1>Trạng thái hệ thống</h1>
      <p className="lead">
        {__MOCK__
          ? "Dữ liệu mô phỏng phục vụ kiểm thử. Lời giải là ví dụ cố định."
          : "Kết nối dịch vụ VietLaw Cloud V2."}
      </p>
      <button
        className="soft"
        onClick={() => {
          refresh();
          model.refresh();
        }}
      >
        Kiểm tra lại
      </button>
      {status}
      {data && (
        <>
          {!data.ready && (
            <div role="status" className="callout">
              Một số chức năng có thể tạm gián đoạn. Bạn vẫn có thể xem bài đã lưu.
            </div>
          )}
          <dl className="health-list">
            {Object.entries({
              "Kho luật": data.corpus_db?.ok,
              "Lưu phiên": data.sessions_db?.ok,
              "Mô hình": data.cloud_llm?.ready,
            }).map(([name, ok]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd className={ok ? "good" : "caution"}>
                  {ok === true ? "Sẵn sàng" : ok === false ? "Chưa sẵn sàng" : "Chưa rõ"}
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
      <details>
        <summary>Thông tin kỹ thuật</summary>
        {model.status}
        <p>Mô hình · {model.data?.active_model || "Chưa rõ"}</p>
        <p>Kho luật · {data?.corpus_db?.corpus_sha256?.slice(0, 12) || "Chưa rõ"}</p>
        <p>Thời gian từng lượt được ghi trong chi tiết lời giải.</p>
      </details>
    </div>
  );
}

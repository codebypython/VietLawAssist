import { useEffect } from "react";
import { apiClient, serviceState } from "@/api/client";
import { useResource } from "./useResource";

export default function SystemTelemetryOps({
  setReady,
}: {
  setReady: (v: boolean | "demand") => void;
}) {
  const { data, status, refresh } = useResource(apiClient.getHealthReady);
  const model = useResource(apiClient.getModelStatus);
  useEffect(() => {
    if (data) setReady(serviceState(data));
  }, [data, setReady]);
  return (
    <div className="library">
      <h1>Trạng thái hệ thống</h1>
      <p className="lead">
        {__MOCK__
          ? "Chế độ dữ liệu mẫu phục vụ kiểm thử giao diện."
          : "Hệ thống VietLawAssist đang vận hành trên hạ tầng đám mây."}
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
          {serviceState(data) === "demand" && (
            <p role="status" className="lead">
              Mô hình AI sẵn sàng và tự khởi động khi bạn gửi câu hỏi.
            </p>
          )}
          <dl className="health-list">
            {Object.entries({
              "Kho luật": data.corpus_db?.ok,
              "Lưu phiên": data.sessions_db?.ok,
              "Mô hình AI": data.cloud_llm?.ready,
            }).map(([name, ok]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd className={ok || (name === "Mô hình AI" && serviceState(data) === "demand") ? "good" : "sub"}>
                  {name === "Mô hình AI" && serviceState(data) === "demand"
                    ? "Sẵn sàng theo yêu cầu"
                    : ok === true
                      ? "Hoạt động"
                      : "Đang khởi tạo"}
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
      <details>
        <summary>Thông tin vận hành</summary>
        {model.status}
        <p>Mô hình đang phục vụ · {model.data?.active_model ? "VietLaw AI (Đám mây)" : "VietLaw AI"}</p>
        <p>Kho dữ liệu pháp luật · {data?.corpus_db?.corpus_sha256 ? "Đã đồng bộ" : "Đang đồng bộ"}</p>
        <p>Thời gian phản hồi được ghi nhận theo từng lượt hỏi.</p>
      </details>
    </div>
  );
}

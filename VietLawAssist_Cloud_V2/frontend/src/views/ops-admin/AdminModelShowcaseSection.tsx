import { Award, Play, ShieldCheck, Sparkles, ThumbsUp } from "lucide-react";
import type { AdminDashboardData } from "@/api/ops";

interface DemoScenario {
  id: string;
  label: string;
  badge: string;
  mode: string;
  query: string;
}

const DEMO_SCENARIOS: DemoScenario[] = [
  {
    id: "inherit",
    label: "Chia thừa kế có thế vị & trích 2/3",
    badge: "Thừa kế BLDS 2015",
    mode: "CIVIL_INHERIT",
    query:
      "Ông A mất năm 2024 để lại di sản 1,8 tỷ đồng, không có nợ. Vợ là bà B còn sống. Ông A có 2 người con là anh C (đã mất trước ông A năm 2022, có 1 con là cháu E) và chị D (bị truất quyền thừa kế bằng di chúc hợp pháp cho ông A toàn bộ di sản cho người bạn là ông F). Hãy phân chia di sản thừa kế theo pháp luật Việt Nam hiện hành.",
  },
  {
    id: "criminal",
    label: "Tuổi chịu TNHS BLHS 2015",
    badge: "Hình sự",
    mode: "CRIMINAL_AGE",
    query:
      "A sinh ngày 10/03/2010. Ngày 15/06/2024, A thực hiện hành vi cướp giật tài sản trị giá 15 triệu đồng (tội rất nghiêm trọng theo BLHS 2015). Hỏi A có phải chịu trách nhiệm hình sự không? Phân tích căn cứ pháp lý theo Điều 12 BLHS 2015 sửa đổi 2017.",
  },
  {
    id: "true-false",
    label: "Nhận định Đúng/Sai lý luận",
    badge: "Nhận định Đúng/Sai",
    mode: "TRUE_FALSE",
    query:
      "Nhận định sau đây Đúng hay Sai? Giải thích ngắn gọn: 'Mọi quy phạm pháp luật đều phải thể hiện đầy đủ cả 3 bộ phận Giả định, Quy định và Chế tài trong cùng một điều luật.'",
  },
];

export function AdminModelShowcaseSection({
  data,
  onLaunchDemoCompare,
}: {
  data: AdminDashboardData;
  onLaunchDemoCompare: (query: string, mode: string) => void;
}) {
  const totalQueries = Number(
    data.business_analytics?.model_usage?.total ?? data.today?.queries ?? 0,
  );
  const fb = data.feedback_summary ?? { total: 0, positive: 0, negative: 0 };
  const satisfactionPct =
    fb.total > 0 ? Math.round((fb.positive / fb.total) * 100) : null;

  return (
    <section className="space-y-4 rounded-xl border border-[#111111] bg-[var(--rail)] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <Award size={17} /> Chỉ số đánh giá mô hình &amp; Kịch bản kiểm thử
          </h2>
          <p className="text-xs opacity-75">
            Tổng hợp kết quả thực nghiệm Blind Judge, thống kê vận hành thực tế và kịch bản kiểm thử nhanh.
          </p>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full bg-[#14532D] px-2.5 py-0.5 text-[11px] font-semibold text-white border-0">
          <ShieldCheck size={12} /> 0 bịa điều luật (14B)
        </span>
      </div>

      {/* 1. Blind Judge Benchmark Matrix */}
      <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4 text-xs">
        <div className="rounded-lg border border-[#111111] bg-[var(--paper)] text-[var(--ink)] p-3 space-y-1">
          <div className="font-semibold">VietLaw 7B - Tiêu chuẩn</div>
          <div className="text-xl font-bold">7,41 / 10</div>
          <p className="opacity-80">50% đề đạt ≥ 8đ · Eval140: 57,9%</p>
        </div>

        <div className="rounded-lg border border-[#111111] bg-[var(--paper)] text-[var(--ink)] p-3 space-y-1">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-[#14532D]">VietLaw 14B - Chuyên sâu</span>
            <Sparkles size={13} className="text-[#14532D]" />
          </div>
          <div className="text-xl font-bold text-[#14532D]">9,44 / 10</div>
          <p className="text-[var(--ink)]">
            94% đạt ≥ 8đ · Bộ khó 145: 8,32/10 (93,8% đúng) · <strong>10/10 Thừa kế</strong> · <strong>0 bịa luật</strong>
          </p>
        </div>

        <div className="rounded-lg border border-[#111111] bg-[var(--paper)] text-[var(--ink)] p-3 space-y-1">
          <div className="font-semibold">Phase 10 Retrieval &amp; Abstain</div>
          <div className="text-xl font-bold">Hit@5: 99,26%</div>
          <p className="opacity-80">Recall@5: 88,68% · Abstain F1 = 1,000 · Multi-Hop FTS5 + BGE-M3</p>
        </div>

        <div className="rounded-lg border border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] p-3 space-y-1">
          <div className="font-semibold">Hồ sơ Beta (3B / 7B-beta)</div>
          <div className="text-sm font-semibold pt-0.5">QLoRA r=16 · Chuẩn 4 mục</div>
          <p className="opacity-80">VietLaw 3B - beta &amp; VietLaw 7B - beta phục vụ đối chứng nhanh.</p>
        </div>
      </div>

      {/* 2. Live Operational Metrics */}
      <div className="grid gap-3 sm:grid-cols-3 text-xs">
        <div className="rounded-lg border border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] px-3 py-2.5">
          <div className="opacity-70">Tổng lượt hỏi đã ghi nhận</div>
          <div className="mt-0.5 text-lg font-bold">{totalQueries.toLocaleString("vi-VN")} lượt</div>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] px-3 py-2.5">
          <div className="flex items-center gap-1 opacity-70">
            <ThumbsUp size={12} /> Tỷ lệ hài lòng (Hữu ích / Tổng)
          </div>
          <div className="mt-0.5 text-lg font-bold">
            {fb.positive}/{fb.total}
            {satisfactionPct !== null ? ` (${satisfactionPct}%)` : " (Chưa có đánh giá)"}
          </div>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--paper)] text-[var(--ink)] px-3 py-2.5">
          <div className="opacity-70">Sự cố ghi nhận gần đây</div>
          <div className="mt-0.5 text-lg font-bold">{data.recent_errors.length} sự cố</div>
        </div>
      </div>

      {/* 3. Quick Test Scenarios */}
      <div className="space-y-2">
        <div className="text-xs font-semibold">Kịch bản kiểm thử nhanh (chuyển sang So sánh 2–4 mô hình)</div>
        <div className="grid gap-2 md:grid-cols-3">
          {DEMO_SCENARIOS.map((sc) => (
            <button
              key={sc.id}
              type="button"
              className="soft flex flex-col items-start gap-1 p-3 text-left text-xs"
              onClick={() => onLaunchDemoCompare(sc.query, sc.mode)}
            >
              <span className="rounded bg-[var(--paper)] text-[var(--ink)]/10 px-1.5 py-0.5 text-[10px] opacity-85">{sc.badge}</span>
              <span className="font-semibold">{sc.label}</span>
              <span className="inline-flex items-center gap-1 text-[11px] opacity-80">
                <Play size={11} /> Nạp vào khung So sánh
              </span>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}

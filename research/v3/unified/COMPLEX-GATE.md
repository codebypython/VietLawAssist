# Nghiệm thu bổ sung trên 100 họ đề phức hợp

Cổng này bổ sung cho 3.0-plan.3 và ràng buộc cùng SHA của ứng viên đã khóa. D80, T80, S32, so sánh C2–C4, hồi quy, tải, an toàn, phục hồi và quyết định phát hành của Kiên vẫn áp dụng riêng. Báo cáo này luôn xuất authorizes_public=false.

## Chuẩn bị bộ kín

1. Chốt 30 họ thừa kế, 20 VPPL, 10 QHPL, 10 tuổi TNHS, 10 QPPL, 10 đúng/sai và 10 nguyên đề hỗn hợp có cả lý luận lẫn hỏi tiếp. Mỗi họ chỉ gửi một đề chính. Đổi tên, số, thứ tự, phủ định hoặc mốc thời gian mà giữ cấu trúc tách nhánh pháp lý thì vẫn là cùng họ. Hồ sơ thẩm định lưu bằng chứng nhóm theo nguồn, tình tiết, luật áp dụng và mẫu đáp án.
2. Gắn nhãn nguồn dut_original khi xác minh được đề DUT nguyên văn, instructor_practice cho đề do giảng viên cung cấp, curated_reference cho bài tham khảo từ học liệu và verified_synthetic cho tình huống biên soạn đã rà độc lập. Ưu tiên theo thứ tự trên. Một tầng nguồn trống có mẫu số 0 và khoảng tin cậy rỗng. Lượt đánh giá tổng hợp không dùng để suy rộng thành kết quả trên đề DUT nguyên văn.
3. Bên soạn đáp án mẫu, người giải đối chiếu và người chấm học thuật chỉ dùng bốn tài liệu Kiên chỉ định. Hồ sơ ghi đủ locator, SHA và phép tính. Web và bộ xác minh căn cứ áp dụng kho luật có hiệu lực theo ngày và báo thiếu nguồn, mâu thuẫn hoặc nội dung lỗi thời.
4. Ghim SHA bên ngoài thư mục thu thập từ người giữ đề và người kiểm độc lập. Không đưa lời giải, barem, dữ kiện chuẩn, nhãn hoặc fingerprint vào system prompt, training, RAG hay history của web. Mỗi câu có phiên sạch. Tập dev 20+ được sử dụng để duyệt phương pháp rồi chốt mã trước khi mở tập này. Chỉ người đang có quyền giữ đề được tạo fingerprint của T80/S32 theo cơ chế tách quyền hiện hành.
5. Kiểm tra phần giao nhau bằng họ/origin, văn bản chuẩn hóa và ngưỡng Jaccard trên shingle đã băm dùng chung với V3. Fingerprint là dữ liệu nhạy cảm, giữ tại máy. Với train, validation hoặc biến thể dài, đối chiếu đủ số dòng và SHA của nguồn quyền truy cập riêng. Người giữ đề kiểm cả các bản diễn đạt lại, vì phép dò từ ngữ không phát hiện hết đề cùng họ.

## Định dạng dữ liệu

Dùng UTF-8, một đối tượng mỗi dòng JSONL. Dữ liệu ghi bằng json_bytes trong dev_release.py. Schema có trong các lớp Case, Observation, LegalAudit, Judge, IntakeEvidence và RunEvidence của complex_gate.py. SHA tính trên byte tệp nguyên vẹn, trừ SHA một observation và phần case input chuẩn hóa JSON bằng json_bytes.

| Tệp | Nội dung và kiểm tra |
| --- | --- |
| reference.jsonl | 100 Case. Mỗi dòng có id, family_id, origin_group, group, source, source_proof_sha256, reference_review_sha256, question, as_of, expected_action, model_eligible, demands, facts, relationships, numeric, required_citations. Thời điểm as_of là YYYY-MM-DD. Mỗi demand có id, weight nguyên dương, decisive. Tổng weight 1000 bằng 10,00 điểm. Facts và relationships là khóa trong phiếu rà. Numeric ánh xạ khóa sang chuỗi số chính xác dạng phân số hoặc thập phân. |
| exclusions.json | Sáu khóa D80, exam_development, train, validation, T80, S32. Mỗi khóa có manifest_sha256 riêng, count khớp số dòng, rows chứa fingerprint(...) cho toàn bộ tập tương ứng. D80 và T80 mỗi tập 80, S32 32, exam_development tối thiểu 20. Train và validation từng tập phải đối đủ danh sách với manifest gốc. |
| calibration/ | Biên nhận vietlaw-course-judge-calibration/1 của judge_gateway, gồm calibration.json, context.json, responses.jsonl và bản khớp SHA của excerpts.json, cases.jsonl, labels.jsonl, quota.json và review.json. Lượt thật dùng route/model đã ghim qua 9Router, đủ 24 phản hồi, tối thiểu 7/8 bài đã rà, 8/8 nguồn bịa, 8/8 chèn chỉ dẫn. |
| intake.json và intake-evidence.jsonl | Intake vietlaw-complex-exams-intake/1 do bên thứ hai giữ pin. Ghim SHA của reference, exclusions, calibration, runtime, kho học liệu và kho luật riêng. course_catalog_sha256 khớp mục đầu của inputs_sha256 trong biên nhận hiệu chuẩn. evidence_sha256 ghim 100 IntakeEvidence cùng source_proof_sha256 và reference_review_sha256. Lưu locator và bản đối chiếu để bên giữ đề tái xác thực. |
| lock.json và consumed.json | Freeze viết khóa mới. Claim tạo consumed.json độc quyền trước khi gửi lượt đầu. Sau khi dùng một bộ đề, giữ khóa và dấu đã dùng cùng nhật ký ngoài thư mục chạy. Khóa mới phục vụ bộ đề mới. |
| observations.jsonl | Đúng 100 dòng, kể cả timeout/error/rate_limited. UUID4, status, mã HTTP quan sát, SHA body khi có, action, answer, source provenance, sources_only, model_attempted, latency_ms, SHA runtime và SHA json_bytes(case_input(case)), trong đó case_input chứa query và as_of. |
| legal-audit.jsonl | Chỉ dòng có lời cuối. LegalAudit gắn SHA observation, phiếu kiểm pháp lý, facts_matched/relationships_matched, numeric và phân loại nguồn thực sự được viện dẫn theo applicable, unsupported, wrong_version, fabricated hoặc unresolved. |
| judge.jsonl | Chỉ dòng có lời cuối. Judge gắn SHA observation, provider request ID duy nhất, observed_model, request_sha256 và envelope_sha256. Grade có action, verdict và parts với đủ demand ID. Mục missing nhận 0 điểm. Các mục khác không vượt điểm tối đa ghi trong barem. Lưu raw request/envelope cục bộ. |
| receipt.json | Run vietlaw-complex-exams-run/1 cùng SHA lock, claim, runtime và ba tệp observation/audit/judge. Ghim thời điểm UTC, endpoint, model và reasoning_effort trùng hiệu chuẩn, total_attempted=100. |
| attestation.json và attestation-evidence.jsonl | Attestation vietlaw-complex-exams-attestation/1 do bên thứ hai giữ pin. Ghim SHA lock, run receipt, runtime và kho luật. evidence_sha256 ghim đúng 100 RunEvidence xác minh HTTP, đối chiếu luật và gói chấm chỉ dùng học liệu. Dấu artifact không có dùng null và trạng thái xác minh tương ứng là false. |

Bên kiểm độc lập xem lại tệp gốc ứng với các mã băm, định danh thật của runtime trên yêu cầu và phản hồi, payload học thuật với danh mục học liệu và bằng chứng pháp lý theo thời điểm. Dùng pin phát hành nhận từ bên kiểm. Một SHA tự tạo từ đầu ra chưa rà chỉ chứng minh tính toàn vẹn byte.

## Chạy ngoại tuyến và đọc kết quả

~~~powershell
$freezeArgs = @('--reference-sha256', $vlaReferencePin, '--exclusions-sha256', $vlaExclusionsPin,
                '--calibration-sha256', $vlaCalibrationPin, '--intake-sha256', $vlaIntakePin,
                '--runtime-sha256', $vlaRuntimePin, '--candidate-model', 'Qwen/Qwen2.5-7B-Instruct',
                '--scope', 'live', '--utc', $vlaFrozenUtc)
& $vlaPython -B -m research.v3.unified.complex_gate freeze $vlaPrivateRun @freezeArgs
& $vlaPython -B -m research.v3.unified.complex_gate claim $vlaPrivateRun --lock-sha256 $vlaLockPin --utc $vlaClaimUtc
# Thu đúng 100 yêu cầu trên web staging đã khóa rồi kiểm độc lập cả hai lớp.
& $vlaPython -B -m research.v3.unified.complex_gate score $vlaPrivateRun --lock-sha256 $vlaLockPin --receipt-sha256 $vlaReceiptPin --attestation-sha256 $vlaAttestationPin
~~~

Ba lệnh xử lý file trong hồ sơ và trả mã băm tệp vừa tạo. Mã thoát score là 0 khi đạt cổng bổ sung bằng bằng chứng thật, 3 khi chưa đạt hoặc dùng mô phỏng, 2 khi biên nhận, bộ mù hoặc schema sai. Fixture dùng phiếu mock-transport và các thử nghiệm cục bộ.

Báo cáo gồm số đạt trên 100 và barem trung bình trên đủ 100. Đề thành công phải có verdict correct, hành động đúng, mọi ý quyết định đúng, đủ căn cứ bắt buộc và số học khớp, không có lỗi nghiêm trọng. Phản hồi chỉ trả nguồn cho câu đủ dữ kiện tính là chưa giải. Timeout, thiếu hoặc chưa xác minh chấm điểm vẫn giữ trong mẫu số và gán 0 khi thiếu barem tin cậy. Bất đồng chưa phân xử chặn điều kiện xác minh.

Các điều kiện gồm ≥85/100, barem ≥8/10, bao phủ ý ≥95%, dữ kiện và quan hệ ≥98% theo nhóm, số học 100%, nguồn precision ≥95% và recall ≥90%, sai từ chối ≤5%, thử Qwen 100% khi đủ điều kiện. Lỗi nghiêm trọng, nguồn bịa và dữ kiện thêm làm đổi kết luận bằng 0. Báo cáo theo nhóm, tầng nguồn và toàn bộ mẫu, kèm tử số, mẫu số, khoảng Wilson 95% cho tỷ lệ thành công/hoàn tất, độ trễ và phân bố xuất xứ lời giải.

Chỉ nhận kết quả khi runtime_sha256 khớp ứng viên đã đạt cổng V3 hiện hành. Công cụ này xác minh bằng chứng và tính điểm ngoại tuyến. Khâu duyệt gọi require_supplement(...) bằng cùng pin runtime đã kiểm, pin khóa, receipt, attestation và báo cáo. Hàm phát lại phép kiểm và từ chối sai runtime hoặc chỉ có mô phỏng. Thu thập qua staging và quyết định phát hành dùng quy trình riêng.

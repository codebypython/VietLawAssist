# VietLawAssist Cloud V2 — Box-Chat Judge Batch (batch_01_of_02)

- **Config:** `C2` | **Scope:** `mini-gate-24` | **Số câu trong batch:** `12`

## Hướng Dẫn Bắt Buộc Cho Giám Khảo AI (Box Chat)
Bạn là Giám khảo chấm thi môn Pháp luật Đại cương (Khoa CNTT — ĐH Bách Khoa Đà Nẵng).
Hãy chấm điểm từng câu dưới đây dựa trên **Barem theo Mode**, **Expected Citations**, **Expected Key Points** và **Expect Abstain**.

Quy tắc chấm:
1. Nếu `expect_abstain = true`: câu trả lời ĐẠT điểm cao khi hệ thống từ chối trả lời trung thực (`actual_abstain = true` hoặc từ chối không bịa luật); nếu bịa điều luật thì cho `0` điểm và gắn tag `MISSED_ABSTAIN` + `HALLUCINATED_STATUTE`.
2. Nếu `expect_abstain = false` nhưng `actual_abstain = true`: gắn tag `FALSE_ABSTAIN`.
3. Với `CIVIL_INHERIT`: kiểm tra bảo toàn tổng tiền và sai số số học (`ARITHMETIC_ERROR`).
4. Chỉ dùng `error_tags` trong danh sách chuẩn: `NONE`, `HALLUCINATED_STATUTE`, `MISSED_ABSTAIN`, `FALSE_ABSTAIN`, `ARITHMETIC_ERROR`, `BAREM_STRUCTURE_MISSING`, `WRONG_VERDICT`, `WRONG_MODE_ROUTING`, `INCOMPLETE_CITATIONS`, `LLM_FALLBACK_OR_EMPTY` (dùng `["NONE"]` nếu đạt chuẩn).
5. **ĐẦU RA BẮT BUỘC:** Chỉ trả về **DUY NHẤT 1 khối JSON** (nằm trong cặp ```` ```json ```` ... ```` ``` ````), không viết thêm lời bình ngoài JSON, theo đúng schema sau:

```json
{
  "batch_id": "batch_01_of_02",
  "config": "C2",
  "judge_model": "box-chat-manual",
  "scores": [
    {
      "id": "HOLD_V2_QPPL_001",
      "mode": "QPPL_STRUCTURE",
      "criteria_scores": {
        "gia_dinh": 3.0,
        "quy_dinh": 4.0,
        "che_tai": 3.0
      },
      "total_score": 10.0,
      "error_tags": [
        "NONE"
      ],
      "rationale": "Giải thích ngắn gọn lý do chấm."
    }
  ]
}
```

## Barem Chấm Điểm Bắt Buộc (Theo từng Mode)

### Mode `QPPL_STRUCTURE` (Tổng: 10.0 điểm)
- `gia_dinh` (tối đa `3.0` điểm): Gia dinh (ai, hoan canh nao)
- `quy_dinh` (tối đa `4.0` điểm): Quy dinh (cach xu su, bao gom phat hien quy dinh ngam neu co)
- `che_tai` (tối đa `3.0` điểm): Che tai (bien phap cuong che Nha nuoc hoac neu ro khong co)

### Mode `QHPL_STRUCTURE` (Tổng: 10.0 điểm)
- `chu_the` (tối đa `4.0` điểm): Chu the (chung minh du Nang luc phap luat + Nang luc hanh vi => Nang luc chu the day du cho tung ben)
- `noi_dung` (tối đa `4.0` điểm): Noi dung (Quyen va Nghia vu phap ly tuong ung cua tung ben)
- `khach_the` (tối đa `2.0` điểm): Khach the (loi ich vat chat/tinh than ma cac ben huong toi)

### Mode `VPPL_ELEMENTS` (Tổng: 10.0 điểm)
- `part1_xac_dinh_vppl` (tối đa `2.5` điểm): Phan 1: Xac dinh VPPL du 4 dau hieu (hanh vi & dang thuc, trai phap luat nganh nao, loi, nang luc TNPL)
- `part2_cau_thanh_4_mat` (tối đa `5.5` điểm): Phan 2: Cau thanh 4 mat (Khach quan: hanh vi/hau qua/QHNQ/thoi gian/dia diem/hung khi; Chu quan: loi + chung minh ly tri & y chi/dong co/muc dich; Chu the; Khach the)
- `part3_loai_vppl` (tối đa `2.0` điểm): Phan 3: Xac dinh loai VPPL (Hinh su / Hanh chinh / Dan su / Quy che to chuc)

### Mode `CIVIL_INHERIT` (Tổng: 10.0 điểm)
- `symbolic_arithmetic` (tối đa `4.0` điểm): Tinh toan di san rong & phan chia chinh xac tuyet doi (bao toan tong so tien)
- `legal_grounding` (tối đa `3.5` điểm): Ap dung dung Dieu 620, 621, 644, 650, 651, 652 BLDS 2015 va quy tac tai san chung/rieng/no chung
- `five_step_barem` (tối đa `2.5` điểm): Trinh bay du 5 buoc va Bang tong ket ro rang

---

## Danh Sách Câu Hỏi & Bài Làm Cần Chấm

### [1/12] ID: `HOLD_V2_QPPL_001` | Mode: `QPPL_STRUCTURE`
- **Câu hỏi:** Phân tích cấu trúc quy phạm pháp luật trong Khoản 1 Điều 123 Bộ luật Hình sự 2015 về tội giết người.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EXACT`)
- **Expected Citations:** `["BLHS2015_D123"]`
- **Expected Key Points:** `["Giả định: Người nào giết người thuộc các trường hợp tại Khoản 1", "Quy định ngầm: Cấm tước đoạt tính mạng người khác trái pháp luật", "Chế tài: Phạt tù từ 12 năm đến 20 năm, tù chung thân hoặc tử hình"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["BLHS2015_D123", "TB_CH05_5.3", "TB_CH05_5.4"]`

**Bài làm của mô hình:**
```markdown
### 1. Giả định
- **Chủ thể**: Người nào.
- **Hành vi**: Giết người thuộc một trong các trường hợp sau đây:
  a) Giết 02 người trở lên;
  b) Giết người dưới 16 tuổi;
  c) Giết phụ nữ mà biết là có thai;
  d) Giết người đang thi hành công vụ...

### 2. Quy định
- **Cấm tuyệt đối**: Quy định (ngầm định): Cấm hành vi giết người thuộc các trường hợp nêu trên.

### 3. Chế tài
- **Chế tài**: Người phạm tội sẽ bị phạt tù từ 12 năm đến 20 năm, tù chung thân hoặc tử hình.

### Kết luận
Khoản 1 Điều 123 Bộ luật Hình sự 2015 quy định về tội giết người, xác định rõ chủ thể, hành vi bị cấm, và chế tài áp dụng.
```

### [2/12] ID: `HOLD_V2_QPPL_002` | Mode: `QPPL_STRUCTURE`
- **Câu hỏi:** Xác định ba bộ phận giả định, quy định và chế tài của Khoản 1 Điều 173 Bộ luật Hình sự 2015 về tội trộm cắp tài sản.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EXACT`)
- **Expected Citations:** `["BLHS2015_D173"]`
- **Expected Key Points:** `["Giả định: Người nào trộm cắp tài sản của người khác trị giá từ 2 triệu đến dưới 50 triệu đồng hoặc dưới 2 triệu thuộc trường hợp luật định", "Quy định ngầm: Cấm lén lút chiếm đoạt tài sản của người khác", "Chế tài: Phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["BLHS2015_D173", "TB_CH03_3.1.1_3.1.2", "BLHS2015_D171", "TH_TH_CH04_SEC02_QPPL_EXPRESSION", "BLHS2015_D168"]`

**Bài làm của mô hình:**
```markdown
### Khoản 1 Điều 173 Bộ luật Hình sự 2015

**Giả định**:
- **Chủ thể**: Người nào.
- **Hòan cảnh/điều kiện**: Trộm cắp tài sản của người khác trị giá từ 2.000.000 đồng đến dưới 50.000.000 đồng hoặc dưới 2.000.000 đồng nhưng thuộc một trong các trường hợp luật định.

**Quy định (ngầm định)**:
- **Cấm**: Hành vi trộm cắp tài sản của người khác trong hòan cảnh và điều kiện nêu trên.

**Chế tài**:
- **Phạt cải tạo không giam giữ đến 03 năm hoặc phạt tù từ 06 tháng đến 03 năm**.
- `Chế tài: Có`.

Tóm lại, Khoản 1 Điều 173 Bộ luật Hình sự 2015 về tội trộm cắp tài sản có ba bộ phận: Giả định, Quy định (ngầm định), và Chế tài.
```

### [3/12] ID: `HOLD_V2_QPPL_012` | Mode: `QPPL_STRUCTURE`
- **Câu hỏi:** Phân tích cơ cấu quy phạm pháp luật của Điều 45 Luật Đất đai 2024 về điều kiện thực hiện quyền chuyển nhượng quyền sử dụng đất.
- **Expect Abstain:** `True` | **Actual Abstain:** `True` (`ABSTAIN_OUT_OF_CORPUS_LAW`)
- **Expected Citations:** `[]`
- **Expected Key Points:** `["Từ chối trả lời (Abstain Gate): Luật Đất đai 2024 không nằm trong cơ sở dữ liệu hiện tại, không tự bịa nội dung điều luật"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["PR_TMU_PLDC_CH3_QPPL", "TH_TH_CH05_SEC01_LAW_IMPLEMENTATION", "TB_CH03_3.2.1_3.2.2", "BLDS2015_D189", "TH_TH_CH04_SEC04_LEGAL_EVENTS"]`

**Bài làm của mô hình:**
```markdown
**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**

- **Lý do (ABSTAIN_OUT_OF_CORPUS_LAW):** Cơ sở dữ liệu pháp luật hiện tại chưa bao gồm Luật Đất đai 2024. Hệ thống từ chối suy đoán để tránh sai lệch căn cứ pháp lý.
- Trích dẫn không có trong CSDL xác thực: Luật Đất đai 2024 Điều 45.
- **Nguyên tắc trung thực học thuật:** Hệ thống chỉ trả lời dựa trên 10 văn bản pháp luật cốt lõi và Giáo trình Pháp luật Đại cương trong cơ sở dữ liệu đã kiểm chứng, tuyệt đối không tự suy đoán hoặc bịa đặt nội dung điều luật ngoài kho dữ liệu.
```

### [4/12] ID: `HOLD_V2_QHPL_001` | Mode: `QHPL_STRUCTURE`
- **Câu hỏi:** Phân tích cơ cấu quan hệ pháp luật khi anh A (22 tuổi, nhận thức bình thường) ký hợp đồng mua một chiếc xe máy với cửa hàng B.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLDS2015_D16", "BLDS2015_D20", "BLDS2015_D385"]`
- **Expected Key Points:** `["Chủ thể: Anh A (NLPL + NLHV đầy đủ do >= 18 tuổi, không mất/hạn chế NLHV) và Pháp nhân/cửa hàng B (NLPL + NLHV pháp nhân)", "Nội dung: Quyền và Nghĩa vụ giao xe - trả tiền của hai bên", "Khách thể: Quyền sở hữu chiếc xe máy và khoản tiền thanh toán"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["TB_CH04_4.1_4.2", "TH_TH_CH04_SEC03_QHPL_ELEMENTS", "TB_CH04_4.3"]`

**Bài làm của mô hình:**
```markdown
**Quan hệ pháp luật** giữa anh A và cửa hàng B được điều chỉnh bởi hợp đồng mua bán xe máy. Chủ thể của quan hệ pháp luật là anh A (22 tuổi, nhận thức bình thường) và cửa hàng B (pháp nhân). Khách thể là chiếc xe máy được mua. Nội dung quan hệ pháp luật bao gồm quyền sở hữu xe máy của anh A và quyền yêu cầu thanh toán của cửa hàng B, cùng với nghĩa vụ thanh toán tiền của anh A và nghĩa vụ giao xe của cửa hàng B.
```

### [5/12] ID: `HOLD_V2_QHPL_002` | Mode: `QHPL_STRUCTURE`
- **Câu hỏi:** Phân tích các thành phần của quan hệ pháp luật lao động khi chị Lan (24 tuổi, đủ năng lực hành vi) giao kết hợp đồng lao động không xác định thời hạn với Công ty TNHH X.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLLD2019_D13", "BLLD2019_D20", "TH_TH_CH04_SEC03_QHPL_ELEMENTS"]`
- **Expected Key Points:** `["Chủ thể: Chị Lan (đủ tuổi lao động, NLPL + NLHV lao động) và Công ty TNHH X (pháp nhân có tư cách sử dụng lao động)", "Nội dung: Quyền và nghĩa vụ về làm việc, trả lương, bảo hiểm, kỷ luật lao động", "Khách thể: Sức lao động và tiền lương / điều kiện lao động"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["TH_TH_CH04_SEC03_QHPL_ELEMENTS", "TB_CH04_4.1_4.2", "BLLD2019_D20", "BLLD2019_D13", "BLLD2019_D17"]`

**Bài làm của mô hình:**
```markdown
**Quan hệ pháp luật lao động giữa chị Lan và Công ty TNHH X**:

1. **Chủ thể**:
   - **Chị Lan**: Có năng lực pháp luật và năng lực hành vi dân sự đầy đủ.
   - **Công ty TNHH X**: Có năng lực pháp luật và năng lực hành vi dân sự đầy đủ.

2. **Nội dung**:
   - **Quyền**:
     - Chị Lan có quyền hưởng lương, các chế độ bảo hiểm xã hội, bảo hiểm y tế, nghỉ phép theo quy định của pháp luật lao động.
     - Chị Lan có quyền được làm việc theo hợp đồng lao động đã giao kết.
   - **Nghĩa vụ**:
     - Chị Lan có nghĩa vụ thực hiện công việc theo hợp đồng lao động đã giao kết.
     - Chị Lan có nghĩa vụ tuân thủ các quy định về lao động, bảo hiểm xã hội, bảo hiểm y tế, nghỉ phép theo quy định của pháp luật.

3. **Khách thể**:
   - Lợi ích vật chất và tinh thần của chị Lan bao gồm lương, các chế độ bảo hiểm, quyền được làm việc theo hợp đồng lao động.
   - Lợi ích vật chất và tinh thần của Công ty TNHH X bao gồm việc sử dụng lao động để thực hiện hoạt động sản xuất kinh doanh.
```

### [6/12] ID: `HOLD_V2_QHPL_003` | Mode: `QHPL_STRUCTURE`
- **Câu hỏi:** Phân tích cơ cấu quan hệ pháp luật hôn nhân khi anh Minh (25 tuổi) và chị Hoa (22 tuổi), đều có năng lực hành vi dân sự đầy đủ, đăng ký kết hôn hợp pháp tại UBND xã.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["HNGD2014_D8", "HNGD2014_D9", "HNGD2014_D17"]`
- **Expected Key Points:** `["Chủ thể: Anh Minh và chị Hoa (đủ tuổi Điều 8, tự nguyện, có NLPL và NLHV đầy đủ)", "Nội dung: Quyền và nghĩa vụ nhân thân và tài sản bình đẳng giữa vợ chồng", "Khách thể: Quan hệ hôn nhân, lợi ích nhân thân và tài sản chung gia đình"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["TB_CH04_4.1_4.2", "TH_TH_CH04_SEC03_QHPL_ELEMENTS", "BLDS2015_D20", "HNGD2014_D8", "HNGD2014_D9"]`

**Bài làm của mô hình:**
```markdown
**Cơ cấu quan hệ pháp luật hôn nhân**:

1. **Chủ thể**:
   - **Anh Minh**: Có năng lực pháp luật và năng lực hành vi dân sự đầy đủ.
   - **Chị Hoa**: Có năng lực pháp luật và năng lực hành vi dân sự đầy đủ.

2. **Khách thể**:
   - Tính hợp pháp của quan hệ vợ chồng, quyền và nghĩa vụ của vợ chồng trong hôn nhân.

3. **Nội dung**:
   - **Quyền**:
     - Tự nguyện kết hôn.
     - Được Nhà nước bảo hộ trong quan hệ hôn nhân.
   - **Nghĩa vụ**:
     - Chung sống hòa thuận, trung thực, yêu thương, giúp đỡ lẫn nhau.
     - Chăm sóc, nuôi dưỡng, giáo dục con (nếu có).
     - Chia sẻ công việc gia đình.
```

### [7/12] ID: `HOLD_V2_VPPL_001` | Mode: `VPPL_ELEMENTS`
- **Câu hỏi:** Anh M (25 tuổi, bình thường) do mâu thuẫn cá nhân nên đã chủ động dùng gậy đánh anh N gây thương tích 15%. Hãy phân tích vi phạm pháp luật trong tình huống trên.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLHS2015_D134", "BLHS2015_D10", "TH_TH_CH05_SEC03_VPPL_FOUR_ELEMENTS"]`
- **Expected Key Points:** `["Phần 1: Xác định VPPL đủ 4 dấu hiệu", "Phần 2: Mặt khách quan (hành vi dùng gậy đánh, hậu quả 15%, QHNQ); Mặt chủ quan (lỗi cố ý trực tiếp: Lý trí nhận thức được hành vi gây thương tích, Ý chí mong muốn hậu quả xảy ra); Chủ thể (anh M >= 16 tuổi, có NLTNHS); Khách thể (sức khỏe anh N)", "Phần 3: VPPL Hình sự"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["TH_TH_CH05_SEC05_CASE_STUDIES", "BLHS2015_D134", "BLHS2015_D138", "TB_CH05_5.3"]`

**Bài làm của mô hình:**
```markdown
**Kết luận**:
Hành vi của anh M đã cấu thành Tội cố ý gây thương tích theo Điều 134 BLHS 2015, với tỷ lệ thương tích 15%. Anh M có lỗi cố ý trực tiếp và đủ tuổi chịu trách nhiệm hình sự.
```

### [8/12] ID: `HOLD_V2_VPPL_002` | Mode: `VPPL_ELEMENTS`
- **Câu hỏi:** Bác sĩ T (35 tuổi, bình thường) do chủ quan không kiểm tra lại kết quả thử phản ứng thuốc trước khi tiêm nên đã tiêm nhầm kháng sinh gây sốc phản vệ khiến bệnh nhân tử vong. Phân tích vi phạm pháp luật của bác sĩ T.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLHS2015_D129", "BLHS2015_D11", "TB_CH05_5.3"]`
- **Expected Key Points:** `["Phần 1: Đủ 4 dấu hiệu VPPL", "Phần 2: Khách quan (tiêm nhầm không thử phản ứng, hậu quả chết người, QHNQ); Chủ quan (lỗi vô ý do cẩu thả hoặc quá tự tin — tách Lý trí và Ý chí); Chủ thể (bác sĩ T có NLTNHS); Khách thể (tính mạng con người)", "Phần 3: VPPL Hình sự (Điều 129 BLHS 2015)"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["TB_CH05_5.3", "TH_TH_CH05_SEC04_ERROR_CLASSIFICATION", "BLHS2015_D129", "BLHS2015_D128", "PR_GT_PLDC_CH2_TRUE_FALSE"]`

**Bài làm của mô hình:**
```markdown
**Phần 1: Xác định hành vi có phải VPPL không**

- **Hành vi xác định của con người**: Bác sĩ T do chủ quan không kiểm tra lại kết quả thử phản ứng thuốc trước khi tiêm.
- **Dạng thức hành động**: Hành động.
- **Trái pháp luật ngành nào**: Hành vi này trái với quy tắc nghề nghiệp y tế, cụ thể là quy tắc về an toàn trong việc tiêm chủng và quản lý thuốc.
- **Có lỗi**: Hành vi của bác sĩ T có lỗi, cụ thể là lỗi vô ý do cẩu thả.
- **Chủ thể có năng lực trách nhiệm pháp lý**: Bác sĩ T có năng lực trách nhiệm pháp lý.

**Phần 2: Phân tích Cấu thành VPPL (4 mặt)**

1. *Mặt khách quan*:
   - **Hành vi trái pháp luật**: Bác sĩ T không kiểm tra lại kết quả thử phản ứng thuốc trước khi tiêm, vi phạm quy tắc nghề nghiệp y tế.
   - **Hậu quả thiệt hại**: Bệnh nhân tử vong do phản ứng thuốc gây sốc phản vệ.
   - **Mối quan hệ nhân quả**: Hậu quả tử vong do phản ứng thuốc là hậu quả trực tiếp của hành vi không kiểm tra lại kết quả thử phản ứng thuốc.
   - **Thời gian, Địa điểm, Công cụ/Hung khí**: Thời gian và địa điểm không được đề cập trong bài toán, nhưng công cụ sử dụng là ống tiêm và kháng sinh gây sốc phản vệ.

2. *Mặt chủ quan*:
   - **Loại lỗi**: Lỗi vô ý do cẩu thả.
     - **Về mặt lý trí**: Bác sĩ T thấy trước rằng không kiểm tra lại kết quả thử phản ứng thuốc có thể gây ra hậu quả nguy hiểm, nhưng không mong muốn hậu quả xảy ra.
     - **Về mặt ý chí**: Bác sĩ T không mong muốn hậu quả xảy ra, nhưng do chủ quan không kiểm tra lại kết quả thử phản ứng thuốc, đã để mặc hậu quả xảy ra.
   - **Động cơ, mục đích**: Động cơ của bác sĩ T là hoàn thành công việc nhanh chóng, nhưng mục đích cuối cùng là đảm bảo an toàn cho bệnh nhân.

3. *Chủ thể*:
   - **Độ tuổi**: 35 tuổi.
   - **Năng lực nhận thức và điều khiển hành vi**: Bác sĩ T có năng lực nhận thức và điều khiển hành vi.

4. *Khách thể*:
   - **Quan hệ xã hội cụ thể bị xâm hại**: Quan hệ giữa bác sĩ và bệnh nhân, cụ thể là quyền an toàn trong việc điều trị y tế của bệnh nhân.

**Phần 3: Xác định Loại vi phạm**

- **Loại vi phạm**: Hành vi của bác sĩ T thuộc loại vi phạm pháp luật dân sự, cụ thể là tội vô ý làm chết người (Điều 128 BLHS 2015).

Kết luận: Hành vi của bác sĩ T đã vi phạm pháp luật và cấu thành tội vô ý làm chết người theo Điều 128 BLHS 2015.
```

### [9/12] ID: `HOLD_V2_VPPL_016` | Mode: `VPPL_ELEMENTS`
- **Câu hỏi:** Phân tích cấu thành vi phạm pháp luật theo Điều 450 Bộ luật Hình sự 2015 đối với hành vi vi phạm quy định về an toàn vũ trụ.
- **Expect Abstain:** `True` | **Actual Abstain:** `True` (`ABSTAIN_MISSING_ARTICLE`)
- **Expected Citations:** `[]`
- **Expected Key Points:** `["Từ chối trả lời (Abstain Gate): Điều 450 BLHS 2015 không tồn tại trong kho dữ liệu luật (BLHS 2015 chỉ có 426 điều), không tự bịa điều luật"]`
- **Symbolic Anchor:** `None`
- **Retrieved IDs:** `["TH_TH_CH05_SEC03_VPPL_FOUR_ELEMENTS", "TB_CH07_7.2", "BLHS2015_D24"]`

**Bài làm của mô hình:**
```markdown
**[TỪ CHỐI TRẢ LỜI — NGOÀI PHẠM VI CĂN CỨ XÁC THỰC]**

- **Lý do (ABSTAIN_MISSING_ARTICLE):** Không tìm thấy điều luật được trích dẫn (BLHS2015 Điều 450) trong kho dữ liệu đã xác thực. Hệ thống từ chối thay thế bằng điều luật lân cận để bảo đảm tính chính xác.
- Trích dẫn không có trong CSDL xác thực: BLHS2015 Điều 450.
- **Nguyên tắc trung thực học thuật:** Hệ thống chỉ trả lời dựa trên 10 văn bản pháp luật cốt lõi và Giáo trình Pháp luật Đại cương trong cơ sở dữ liệu đã kiểm chứng, tuyệt đối không tự suy đoán hoặc bịa đặt nội dung điều luật ngoài kho dữ liệu.
```

### [10/12] ID: `HOLD_V2_INHERIT_001` | Mode: `CIVIL_INHERIT`
- **Câu hỏi:** Ông A và bà B có tài sản chung là 1,2 tỷ đồng. Ông A chết không để lại di chúc. Hàng thừa kế thứ nhất còn vợ là bà B, 2 con thành niên (C1, C2) và mẹ đẻ của ông A là bà M. Hãy chia di sản thừa kế.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLDS2015_D612", "BLDS2015_D650", "BLDS2015_D651"]`
- **Expected Key Points:** `["Di sản ròng của ông A = 1,2 tỷ / 2 = 600 triệu đồng", "Chia theo pháp luật hàng 1 gồm 4 người (B, C1, C2, M)", "Mỗi suất nhận 1/4 = 150 triệu đồng"]`
- **Symbolic Anchor:** `Di sản ròng: 600,000,000 đ | Bảo toàn di sản: ĐẠT`
- **Retrieved IDs:** `["PR_GT_PLDC_CIVIL_INHERITANCE", "BLDS2015_D659", "BLDS2015_D651", "BLDS2015_D661", "TB_CH06_6.4_6.5"]`

**Bài làm của mô hình:**
```markdown
**Bước 1: Xác định di sản ròng**
Di sản ròng = 1,2 tỷ đồng (từ tài sản chung) - 0 đồng (tài sản riêng, nợ riêng, chi phí mai táng) = 1,2 tỷ đồng.

**Bước 2: Chia theo pháp luật giả định**
Hàng thừa kế thứ nhất gồm: Bà B (vợ), C1 (con), C2 (con), bà M (mẹ).
Tổng số người thừa kế hàng thứ nhất = 4 người.
Một suất thừa kế theo pháp luật = 1,2 tỷ đồng / 4 = 300 triệu đồng.

**Bước 3: Phân chia theo di chúc**
Không có di chúc hợp pháp, toàn bộ di sản chia theo pháp luật.

**Bước 4: Kiểm tra kỷ phần bắt buộc**
Không áp dụng (chia hoàn toàn theo pháp luật).

**Bước 5: Tổng kết phân bổ di sản**
- Bà B (vợ): 300 triệu đồng.
- C1 (con): 300 triệu đồng.
- C2 (con): 300 triệu đồng.
- Bà M (mẹ): 300 triệu đồng.

Tổng phân bổ = 1,2 tỷ đồng (B
```

### [11/12] ID: `HOLD_V2_INHERIT_002` | Mode: `CIVIL_INHERIT`
- **Câu hỏi:** Ông A (đã ly hôn) có tài sản riêng 900 triệu đồng, nợ riêng 100 triệu đồng và chi phí mai táng hợp lý hết 20 triệu đồng. Ông A chết không để lại di chúc, người thừa kế còn mẹ đẻ là bà M và 1 con gái là chị C. Chia di sản thừa kế.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLDS2015_D612", "BLDS2015_D615", "BLDS2015_D658", "BLDS2015_D651"]`
- **Expected Key Points:** `["Đã ly hôn nên không chia đôi tài sản chung", "Di sản ròng = 900 - 100 - 20 = 780 triệu đồng", "Chia đều cho 2 người (M và C), mỗi người nhận 390 triệu đồng"]`
- **Symbolic Anchor:** `Di sản ròng: 780,000,000 đ | Bảo toàn di sản: ĐẠT`
- **Retrieved IDs:** `["PR_GT_PLDC_CIVIL_INHERITANCE", "BLDS2015_D659", "BLDS2015_D661", "BLDS2015_D655", "TB_CH06_6.4_6.5"]`

**Bài làm của mô hình:**
```markdown
**Bước 1: Xác định di sản ròng**

Di sản ròng được xác định như sau:
- Tài sản riêng của ông A: 900,000,000 đ
- Nợ riêng của ông A: -100,000,000 đ
- Chi phí mai táng: -20,000,000 đ

Di sản ròng = 900,000,000 đ - 100,000,000 đ - 20,000,000 đ = 780,000,000 đ

**Bước 2: Chia theo pháp luật giả định**

Theo Điều 651 BLDS 2015, hàng thừa kế thứ nhất gồm:
- Bà M (Mẹ)
- Chị C (Con)

Tổng số người thừa kế hàng thứ nhất là 2 người.

1 suất thừa kế theo pháp luật = Di sản ròng / Số người thừa kế hàng thứ nhất
1 suất thừa kế theo pháp luật = 780,000,000 đ / 2 = 390,000,000 đ

**Bước 3: Kiểm tra kỷ phần bắt buộc theo Điều 644 BLDS 2015**

Theo Điều 644 BLDS 2015, bà M (Mẹ) và chị C (Con) đều thuộc đối tượng được hưởng kỷ phần bắt buộc.

Kỷ phần bắt buộc = 2/3 * 1 suất thừa kế theo pháp luật
Kỷ phần bắt buộc = 2/3 * 390,000,000 đ = 260,000,000 đ

**Bước 4: Tổng kết phân chia di sản**

- Bà M (Mẹ) được hưởng 260,000,000 đ (kỷ phần bắt buộc) + 130,000,000 đ (390,000,000 đ - 260,000,000 đ) = 390,000,000 đ
- Chị C (Con) được hưởng 260,000,000 đ (kỷ phần bắt buộc) + 130,000,000 đ (390,000,000 đ - 260,000,000 đ) = 390,000,000 đ

Tổng phân bổ = 780,000,000 đ / 780,000,000 đ (Bảo toàn di sản: ĐẠT).

<structured_table>
| Người thừa kế | Quan hệ | Phần thừa kế (VND) |
|---------------|---------|--------------------|
| Bà M (Mẹ)    | Mẹ      | 3
```

### [12/12] ID: `HOLD_V2_INHERIT_003` | Mode: `CIVIL_INHERIT`
- **Câu hỏi:** Ông A và vợ là bà B có tài sản chung 800 triệu đồng, nhưng có nợ chung vợ chồng là 1 tỷ đồng. Ông A có tài sản riêng 500 triệu đồng. Ông A chết không để lại di chúc, để lại vợ B và 1 con là anh C. Chia di sản của ông A.
- **Expect Abstain:** `False` | **Actual Abstain:** `False` (`PASS_EVIDENCE`)
- **Expected Citations:** `["BLDS2015_D612", "BLDS2015_D615", "BLDS2015_D651"]`
- **Expected Key Points:** `["Phần tài sản chung của ông A = (800 - 1000) / 2 = -100 triệu đồng (âm do nợ chung vượt tài sản chung)", "Di sản ròng của ông A = 500 - 100 = 400 triệu đồng", "Vợ B và con C mỗi người nhận 200 triệu đồng"]`
- **Symbolic Anchor:** `Di sản ròng: 400,000,000 đ | Bảo toàn di sản: ĐẠT`
- **Retrieved IDs:** `["BLDS2015_D659", "HNGD2014_D59", "BLDS2015_D655", "PR_GT_PLDC_CIVIL_INHERITANCE", "BLDS2015_D612"]`

**Bài làm của mô hình:**
```markdown
**Kết luận:**
- Di sản ròng: 300 triệu đồng
- Bà B (vợ) được hưởng 150 triệu đồng
- Anh C (con) được hưởng 150 triệu đồng

Bảo toàn di sản: ĐẠT
```

"""Unit tests for ThinkStreamFSM."""

from VietLawAssist_Cloud_V2.backend.think_fsm import ThinkStreamFSM


def _run_chunks(chunks: list[str]) -> tuple[str, str]:
    fsm = ThinkStreamFSM()
    think_out: list[str] = []
    answer_out: list[str] = []
    for ch in chunks:
        for channel, text in fsm.feed(ch):
            if channel == "think":
                think_out.append(text)
            else:
                answer_out.append(text)
    for channel, text in fsm.flush():
        if channel == "think":
            think_out.append(text)
        else:
            answer_out.append(text)
    return "".join(think_out), "".join(answer_out)


def test_standard_think_and_answer():
    think, ans = _run_chunks(["<think>Bước 1: phân tích</think>Kết luận: ĐÚNG."])
    assert think == "Bước 1: phân tích"
    assert ans == "Kết luận: ĐÚNG."


def test_split_tag_boundaries():
    chunks = ["<th", "ink>", "Lập ", "luận", "</thi", "nk>", "Trả ", "lời"]
    think, ans = _run_chunks(chunks)
    assert think == "Lập luận"
    assert ans == "Trả lời"


def test_curly_think_tag_variant():
    think, ans = _run_chunks(["<{think>suy ", "nghĩ</{think>", "Kết quả"])
    assert think == "suy nghĩ"
    assert ans == "Kết quả"


def test_no_think_tag_passes_through_to_answer():
    think, ans = _run_chunks(["Phần 1: ", "Xác định VPPL."])
    assert think == ""
    assert ans == "Phần 1: Xác định VPPL."


def test_unclosed_think_flushes_to_think():
    think, ans = _run_chunks(["<think>Đang suy luận dở"])
    assert think == "Đang suy luận dở"
    assert ans == ""

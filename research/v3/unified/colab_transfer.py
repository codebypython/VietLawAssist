"""Build the Colab Files workflow from the reviewed V2 segment notebook."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile


TEMPLATE_PIN = "b9760fce6cd9996934d3aee937f770cd973f14052474e46db14a92788f6dfc6e"
LAUNCHER_PIN = "7ec30edc85ea9dee7a8184a921d3487ec75760f31a86759b152ebdd14e18a723"


def file_pin(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Tệp chưa tải xong hoặc không hợp lệ: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_job(root, outside_pin):
    packages = list(root.glob("vla-*-private-input.zip"))
    if len(packages) != 1:
        raise ValueError("Tải đúng một ZIP huấn luyện qua bảng Files.")
    package = packages[0]
    if (not re.fullmatch("[a-f0-9]{64}", outside_pin) or package.is_symlink()
            or package.stat().st_size > 2**21 or file_pin(package) != outside_pin):
        raise ValueError("SHA-256 của ZIP huấn luyện không khớp.")
    with ZipFile(package) as archive:
        if archive.namelist().count("job.json") != 1 or archive.getinfo("job.json").file_size > 32768:
            raise ValueError("Thiếu thông tin chặng hợp lệ.")
        job = json.loads(archive.read("job.json"))
    run, arm = job["run_id"], job["arm"]
    start, end = job["segment_start"], job["segment_end"]
    if (not re.fullmatch("vla-[a-z0-9-]{8,60}", run) or arm not in ("C3", "C4")
            or type(start) is not int or type(end) is not int
            or start not in (0, 28, 56, 84) or end > 112
            or end - start not in (28, 56) or (not start and end != 28)):
        raise ValueError("Định danh hoặc mốc kiểm tra của chặng không hợp lệ.")
    prefix = f"{run}-{arm.lower()}-{start:03d}-{end:03d}"
    outputs = [root / (prefix + suffix) for suffix in ("-results.zip", "-results-diagnostics.zip")]
    return package, job, outputs


def download_segment(root, outside_pin, download):
    _, _, outputs = read_job(root, outside_pin.strip().lower())
    found = [p for p in outputs if p.exists() or p.is_symlink()]
    if len(found) != 1:
        raise ValueError("Chưa có đúng một kết quả cho chặng này. Xem status.json trong Files.")
    result = found[0]
    if result == outputs[1]:
        print("Tệp chỉ chứa thông tin chẩn đoán.")
    print("Artifact SHA-256", file_pin(result), result.name, flush=True)
    download(str(result))


def run_segment(root, outside_pin, download):
    outside_pin = outside_pin.strip().lower()
    launcher = root / "vietlaw-v2-segment-launch.py"
    if file_pin(launcher) != LAUNCHER_PIN:
        raise ValueError("SHA-256 của launcher đã thay đổi.")
    package, job, outputs = read_job(root, outside_pin)
    if any(p.exists() or p.is_symlink() for p in outputs):
        raise ValueError("Đã có kết quả. Dùng ô tải lại để tránh huấn luyện trùng.")
    args = [sys.executable, "-I", "-B", str(launcher), str(package), outside_pin]
    resume = job["resume_zip_sha256"]
    if job["segment_start"]:
        matches = [p for p in root.glob("*.zip") if p != package and p.is_file() and not p.is_symlink()
                   and 0 < p.stat().st_size <= 2**30 and file_pin(p) == resume]
        if len(matches) != 1:
            raise ValueError("Cần đúng một ZIP checkpoint khớp SHA-256 của chặng trước.")
        args.extend(["--resume", str(matches[0])])
    elif resume is not None:
        raise ValueError("Chặng đầu không dùng checkpoint.")
    print("Đã kiểm tra đầu vào. Giữ tab mở để nhận ZIP sau khi chạy.", flush=True)
    subprocess.run(args, check=True)
    download_segment(root, outside_pin, download)


def notebook(raw):
    """Only replace instructions and transport. Keep the embedded, pinned GPU launcher intact."""
    if hashlib.sha256(raw).hexdigest() != TEMPLATE_PIN:
        raise ValueError("Unexpected segment notebook template")
    book = json.loads(raw)
    cells = book["cells"]
    brief = """# VietLawAssist V2 trên Colab Free T4

1. Chạy ô 1 và xem **Resources**. Nếu Google báo hết hạn mức GPU, dừng tại đây.
2. Sau khi nhận gói riêng của phiên, chạy ô 2. Trong **Files**, tải ZIP huấn luyện vào /content.
   Khi chạy tiếp, tải thêm ZIP checkpoint đã xác minh vào cùng thư mục. Chờ tải xong.
3. Chạy ô 3 và nhập SHA-256 từ biên nhận gói. Giữ tab mở để trình duyệt nhận ZIP tự động.
4. Nếu cần tải lại, chỉ chạy ô 4. Đối chiếu SHA-256 trên máy và kiểm tra ZIP trước khi
   chọn **Disconnect and delete runtime**. Phiên mới cần gói mới.
"""
    cells[0]["source"] = brief.splitlines(keepends=True)
    imports = """from google.colab import files
from pathlib import Path
from zipfile import ZipFile
import hashlib, json, re, subprocess, sys
"""
    routines = "\n".join(inspect.getsource(f) for f in (file_pin, read_job, download_segment, run_segment))
    launch = ("#@title 3. Chạy chặng và tự tải ZIP kết quả { display-mode: \"form\" }\n"
              + imports + f"LAUNCHER_PIN = {LAUNCHER_PIN!r}\n" + routines
              + '\noutside_pin = input("SHA-256 của ZIP huấn luyện: ").strip().lower()\n'
              + 'run_segment(Path("/content"), outside_pin, files.download)\n')
    retry = """#@title 4. Chỉ tải lại ZIP của chặng này { display-mode: "form" }
download_segment(Path("/content"), outside_pin, files.download)
"""
    for cell, source in zip(cells[3:], (launch, retry), strict=True):
        compile(source, cell["id"], "exec")
        cell["source"] = source.splitlines(keepends=True)
    return json.dumps(book, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = notebook(args.template.read_bytes())
    with args.output.open("xb") as output:
        output.write(data)
    print(hashlib.sha256(data).hexdigest(), args.output)


if __name__ == "__main__":
    main()

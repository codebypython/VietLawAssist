"""
VietLawAssist Unified — Daemon Manager (daemon_manager.py)
==========================================================
Tự động quản lý vòng đời của tiến trình llama-server.exe (C++ GGUF Server).
Tích hợp vào FastAPI lifespan:
- Tự kiểm tra port 8088 khi khởi động; nếu chưa chạy thì tự spawn subprocess ngầm.
- Chờ /health phản hồi 200 OK trước khi cho phép nhận request suy luận.
- Dọn dẹp tiến trình an toàn khi tắt server hoặc chuyển đổi mô hình (3B <-> 7B).
"""

import os
import sys
import time
import socket
import threading
import httpx
import logging
import subprocess
from pathlib import Path
from typing import Optional, Union

logger = logging.getLogger("VietLawAssist.DaemonManager")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
SERVING_DIR = BASE_DIR / "serving"
BIN_DIR = SERVING_DIR / "bin"


def _resolve_models_dir() -> Path:
    """Resolve shared GGUF directory first, falling back to legacy engine/serving/models."""
    env_dir = os.getenv("VIETLAW_SHARED_MODELS_DIR", "").strip()
    if env_dir:
        candidate = Path(env_dir)
        if candidate.exists():
            return candidate
    shared_sibling = BASE_DIR.parent.parent / "_shared_models"
    if shared_sibling.exists():
        return shared_sibling
    return SERVING_DIR / "models"


MODELS_DIR = _resolve_models_dir()

DEFAULT_3B_MODEL = MODELS_DIR / "qwen2.5-3b-vietlaw-q4_k_m.gguf"
DEFAULT_7B_MODEL = MODELS_DIR / "qwen2.5-7b-vietlaw-q4_k_m.gguf"

# Native LoRA Architecture Paths
DEFAULT_3B_BASE = MODELS_DIR / "qwen2.5-3b-instruct-q4_k_m.gguf"
DEFAULT_3B_LORA = MODELS_DIR / "vietlaw_lora_3b.gguf"
DEFAULT_7B_BASE = MODELS_DIR / "qwen2.5-7b-instruct-q4_k_m.gguf"
DEFAULT_7B_LORA = MODELS_DIR / "vietlaw_lora_7b.gguf"

DEFAULT_SERVER_BIN = BIN_DIR / ("llama-server.exe" if sys.platform == "win32" else "llama-server")
DEFAULT_URL = os.getenv("VIETLAW_GGUF_URL", "http://127.0.0.1:8088")


class DaemonManager:
    """Quản lý tiến trình daemon llama-server C++ (Hỗ trợ cả Pre-merged và Modular Native LoRA Serving)."""

    @staticmethod
    def _extract_port(url: Optional[str], fallback: int = 8088) -> int:
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url or "")
            return int(parsed.port) if parsed.port else fallback
        except Exception:
            return fallback

    def __init__(self, server_url: str = None):
        self.server_url = server_url or DEFAULT_URL
        self._base_server_url = self.server_url
        self.active_port: int = self._extract_port(self.server_url, fallback=8088)
        self.process: Optional[subprocess.Popen] = None
        self.active_model_type: str = "3b"
        self.active_ctx_size: int = 8192
        self.active_model_path: Optional[Path] = None
        self.active_lora_path: Optional[Path] = None
        self._external_probe_cache: dict = {"ts": 0.0, "n_ctx": 0, "model_type": None, "model_path": "", "lora_path": None}
        self._log_file = None
        self._lock = threading.RLock()

    def resolve_model_file(self, preferred_path: Path, patterns: list[str], exclude_substr: list[str] = None) -> Path:
        """Tự động phát hiện tệp mô hình theo đường dẫn chỉ định hoặc quét đệ quy các thư mục dự án."""
        if preferred_path and preferred_path.exists():
            return preferred_path
        # Không tự ý quét fallback nếu preferred_path được đặt tường minh ở nơi khác (ví dụ trong unit tests)
        if preferred_path and preferred_path.parent != MODELS_DIR:
            return preferred_path

        search_dirs = [
            MODELS_DIR,
            BASE_DIR.parent / "academic_governance" / "result-training",
        ]
        exclude_substr = [s.lower() for s in (exclude_substr or [])]
        for sdir in search_dirs:
            if not sdir.exists():
                continue
            for pat in patterns:
                for match in sdir.glob(pat):
                    if match.is_file():
                        fname = match.name.lower()
                        if any(exc in fname for exc in exclude_substr):
                            continue
                        return match
        return preferred_path

    def get_model_spec(self, model_type: str = "3b") -> dict:
        """
        Xác định đặc tả mô hình, tự động phát hiện giữa chế độ Pre-merged và Native LoRA.
        Hỗ trợ: '3b', '7b', 'native_lora', '3b_lora', '7b_lora'.
        """
        model_type = model_type.lower()

        # Resolve paths dynamically with fallback discovery and exclusion rules
        m_7b_merged = self.resolve_model_file(DEFAULT_7B_MODEL, ["*7b*vietlaw*.gguf", "*vietlaw*7b*.gguf"], exclude_substr=["lora"])
        m_7b_base = self.resolve_model_file(DEFAULT_7B_BASE, ["*7b*instruct*.gguf"], exclude_substr=["lora", "vietlaw"])
        m_7b_lora = self.resolve_model_file(DEFAULT_7B_LORA, ["*lora*7b*.gguf", "*7b*lora*.gguf"])

        m_3b_merged = self.resolve_model_file(DEFAULT_3B_MODEL, ["*3b*vietlaw*.gguf", "*vietlaw*3b*.gguf"], exclude_substr=["lora"])
        m_3b_base = self.resolve_model_file(DEFAULT_3B_BASE, ["*3b*instruct*.gguf"], exclude_substr=["lora", "vietlaw"])
        m_3b_lora = self.resolve_model_file(DEFAULT_3B_LORA, ["*lora*3b*.gguf", "*3b*lora*.gguf"])

        if model_type in ["7b", "7b_lora"]:
            # 1. Pre-merged model (chỉ ưu tiên khi không chỉ định rõ lora-only)
            if model_type != "7b_lora" and m_7b_merged.exists():
                return {
                    "model_type": "7b",
                    "mode": "merged",
                    "model_path": m_7b_merged,
                    "lora_path": None,
                    "is_ready": True,
                    "display_name": "Qwen2.5-7B-VietLaw (Pre-merged GGUF)",
                    "file_name": m_7b_merged.name
                }
            # 2. Modular Native LoRA (Official Base GGUF + VietLaw LoRA GGUF)
            if m_7b_base.exists() and m_7b_lora.exists():
                return {
                    "model_type": "7b",
                    "mode": "native_lora",
                    "model_path": m_7b_base,
                    "lora_path": m_7b_lora,
                    "is_ready": True,
                    "display_name": "Qwen2.5-7B-VietLaw (Native LoRA Serving)",
                    "file_name": f"{m_7b_base.name} + {m_7b_lora.name}"
                }
            # 3. Base model only (Chưa gắn LoRA)
            if model_type != "7b_lora" and m_7b_base.exists():
                return {
                    "model_type": "7b",
                    "mode": "base_only",
                    "model_path": m_7b_base,
                    "lora_path": None,
                    "is_ready": True,
                    "display_name": "Qwen2.5-7B-Instruct (Base Only)",
                    "file_name": m_7b_base.name
                }
            return {
                "model_type": "7b",
                "mode": "missing",
                "model_path": None,
                "lora_path": m_7b_lora if m_7b_lora.exists() else None,
                "is_ready": False,
                "display_name": "Qwen2.5-7B-VietLaw (Chưa có Base GGUF)" if m_7b_lora.exists() else "Qwen2.5-7B-VietLaw (Chưa có tệp)",
                "file_name": (
                    f"Cần tải: {m_7b_base.name} (Đã có sẵn {m_7b_lora.name})"
                    if m_7b_lora.exists()
                    else f"{m_7b_merged.name} hoặc {m_7b_base.name} + {m_7b_lora.name}"
                )
            }
        elif model_type in ["native_lora", "lora"]:
            # Tự động chọn Native LoRA khả dụng nhất (ưu tiên 3B rồi 7B)
            if m_3b_base.exists() and m_3b_lora.exists():
                return self.get_model_spec("3b_lora")
            if m_7b_base.exists() and m_7b_lora.exists():
                return self.get_model_spec("7b_lora")
            existing_lora = m_3b_lora if m_3b_lora.exists() else (m_7b_lora if m_7b_lora.exists() else None)
            return {
                "model_type": "native_lora",
                "mode": "missing",
                "model_path": None,
                "lora_path": existing_lora,
                "is_ready": False,
                "display_name": "Native LoRA Serving (Cần Base GGUF)",
                "file_name": "qwen2.5-3b-instruct-q4_k_m.gguf hoặc qwen2.5-7b-instruct-q4_k_m.gguf"
            }
        else: # 3b hoặc 3b_lora
            # 1. Pre-merged model
            if model_type != "3b_lora" and m_3b_merged.exists():
                return {
                    "model_type": "3b",
                    "mode": "merged",
                    "model_path": m_3b_merged,
                    "lora_path": None,
                    "is_ready": True,
                    "display_name": "Qwen2.5-3B-VietLaw (Pre-merged GGUF)",
                    "file_name": m_3b_merged.name
                }
            # 2. Modular Native LoRA
            if m_3b_base.exists() and m_3b_lora.exists():
                return {
                    "model_type": "3b",
                    "mode": "native_lora",
                    "model_path": m_3b_base,
                    "lora_path": m_3b_lora,
                    "is_ready": True,
                    "display_name": "Qwen2.5-3B-VietLaw (Native LoRA Serving)",
                    "file_name": f"{m_3b_base.name} + {m_3b_lora.name}"
                }
            # 3. Base model only
            if model_type != "3b_lora" and m_3b_base.exists():
                return {
                    "model_type": "3b",
                    "mode": "base_only",
                    "model_path": m_3b_base,
                    "lora_path": None,
                    "is_ready": True,
                    "display_name": "Qwen2.5-3B-Instruct (Base Only)",
                    "file_name": m_3b_base.name
                }
            return {
                "model_type": "3b",
                "mode": "missing",
                "model_path": None,
                "lora_path": m_3b_lora if m_3b_lora.exists() else None,
                "is_ready": False,
                "display_name": "Qwen2.5-3B-VietLaw (Chưa có Base GGUF)" if m_3b_lora.exists() else "Qwen2.5-3B-VietLaw (Chưa có tệp)",
                "file_name": (
                    f"Cần tải: {m_3b_base.name} (Đã có sẵn {m_3b_lora.name})"
                    if m_3b_lora.exists()
                    else f"{m_3b_merged.name}"
                )
            }

    def get_model_path(self, model_type: str = "3b") -> Optional[Path]:
        """Lấy đường dẫn tệp GGUF chính tương ứng với cấu hình 3B hoặc 7B."""
        spec = self.get_model_spec(model_type)
        return spec.get("model_path")

    def get_server_bin(self) -> Optional[Path]:
        """Tìm tệp thực thi llama-server."""
        candidate = BIN_DIR / ("llama-server.exe" if sys.platform == "win32" else "llama-server")
        if candidate.exists():
            return candidate
        if DEFAULT_SERVER_BIN.exists() and DEFAULT_SERVER_BIN.parent == BIN_DIR:
            return DEFAULT_SERVER_BIN
        # Fallback kiểm tra PATH
        import shutil
        bin_in_path = shutil.which("llama-server.exe" if sys.platform == "win32" else "llama-server")
        if bin_in_path:
            return Path(bin_in_path)
        return None

    def detect_cuda_support(self, server_bin: Optional[Path] = None) -> bool:
        """Kiểm tra xem thư mục binary có chứa thư viện CUDA backend (ggml-cuda / cudart) hay không."""
        search_dirs = [BIN_DIR]
        if server_bin is not None and server_bin.parent not in search_dirs:
            search_dirs.insert(0, server_bin.parent)

        cuda_patterns = [
            "ggml-cuda.dll",
            "cudart64_*.dll",
            "cublas64_*.dll",
            "libggml-cuda.so*",
        ]
        for sdir in search_dirs:
            if not sdir.exists():
                continue
            for pat in cuda_patterns:
                if any(sdir.glob(pat)):
                    return True
        return False

    @staticmethod
    def _query_free_vram_mib() -> Optional[int]:
        """Truy vấn VRAM trống thực tế (MiB) qua nvidia-smi để tránh tràn Shared RAM PCIe khi offload 7B."""
        try:
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if res.returncode == 0 and res.stdout.strip():
                vals = [int(ln.strip()) for ln in res.stdout.strip().splitlines() if ln.strip().isdigit()]
                if vals:
                    return max(vals)
        except Exception:
            pass
        return None

    def _adapt_ngl_to_free_vram(self, model_type: str, base_ngl: int) -> int:
        """Điều chỉnh -ngl thực tế theo VRAM trống trên RTX 3050 4GB khi chạy tiến trình thật tránh tràn Shared RAM PCIe."""
        if base_ngl <= 0:
            return base_ngl
        free_mib = self._query_free_vram_mib()
        if free_mib is None:
            return base_ngl
        mt = (model_type or "3b").lower()
        if "7b" in mt:
            if free_mib >= 3750:
                return base_ngl
            if free_mib >= 2950:
                return min(base_ngl, 14)
            if free_mib >= 2450:
                return min(base_ngl, 11)
            return min(base_ngl, 8)
        if free_mib < 1700:
            return 0
        if free_mib < 2150:
            return min(base_ngl, 24)
        return base_ngl

    def resolve_gpu_layers(
        self,
        model_type: str = "3b",
        n_gpu_layers: Optional[int] = None,
        server_bin: Optional[Path] = None,
    ) -> int:
        """Xác định số lớp GPU offload (-ngl) chuẩn cho RTX 3050 4GB khi có CUDA DLL."""
        if n_gpu_layers is not None:
            return max(0, int(n_gpu_layers))
        env_ngl = os.getenv("VIETLAW_NGL")
        if env_ngl is not None and env_ngl.strip() != "":
            try:
                return max(0, int(env_ngl))
            except ValueError:
                logger.warning("Giá trị VIETLAW_NGL='%s' không hợp lệ; dùng tự động.", env_ngl)
        if self.detect_cuda_support(server_bin=server_bin):
            mt = (model_type or "3b").lower()
            # 3B Q4_K_M (~1.93GB) vừa khít 4GB VRAM; 7B Q4_K_M (~4.68GB) cần offload bán phần tránh CUDA OOM
            return 18 if "7b" in mt else 36
        return 0

    def is_port_bound(self, port: int = 8088, host: str = "127.0.0.1") -> bool:
        """Kiểm tra xem socket port có tiến trình đang lắng nghe không."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.3)
                return s.connect_ex((host, port)) == 0
        except Exception:
            return False

    def is_port_bindable(self, port: int = 8088, host: str = "127.0.0.1") -> bool:
        """Kiểm tra thực chất bằng socket.bind() (phát hiện cả TIME_WAIT / FIN_WAIT trên Windows gây WSAEADDRINUSE)."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE") and sys.platform == "win32":
                    try:
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    except OSError:
                        pass
                s.bind((host, port))
                return True
        except OSError:
            return False
        except Exception:
            return False

    def find_available_port(self, preferred_port: int = 8088, host: str = "127.0.0.1", max_offset: int = 10) -> int:
        """Tìm cổng rảnh thực sự bắt đầu từ preferred_port (8088 -> 8089..8098 nếu gặp TIME_WAIT)."""
        for offset in range(max_offset + 1):
            cand = preferred_port + offset
            is_bound = self.is_port_bound(cand) if host == "127.0.0.1" else self.is_port_bound(port=cand, host=host)
            if not is_bound and self.is_port_bindable(port=cand, host=host):
                return cand
        return preferred_port

    def is_healthy_sync(self, timeout: float = 0.8) -> bool:
        """Kiểm tra đồng bộ xem llama-server có đang lắng nghe tại server_url hiện hành không."""
        try:
            with httpx.Client(timeout=timeout, headers={"Connection": "close"}) as client:
                res = client.get(f"{self.server_url}/health")
                return res.status_code == 200
        except Exception:
            return False

    async def is_healthy_async(self, timeout: float = 0.8) -> bool:
        """Kiểm tra bất đồng bộ xem llama-server có đang hoạt động không."""
        try:
            async with httpx.AsyncClient(timeout=timeout, headers={"Connection": "close"}) as client:
                res = await client.get(f"{self.server_url}/health")
                return res.status_code == 200
        except Exception:
            return False

    @staticmethod
    def _canonical_model_type(raw_type: Optional[str], fallback: str = "3b") -> str:
        low = (raw_type or "").lower().strip()
        if "7b" in low:
            return "7b"
        if "3b" in low:
            return "3b"
        return fallback

    def inspect_running_server(self, timeout: float = 0.6, force_refresh: bool = False) -> dict:
        """
        Dò thông số thực tế (cửa sổ ngữ cảnh n_ctx, đường dẫn model và LoRA adapter) của llama-server đang chạy,
        hỗ trợ cả daemon nội bộ lẫn tiến trình khởi chạy độc lập qua start_all.bat / CLI.
        """
        if self.process is not None:
            proc_alive = (not hasattr(self.process, "poll")) or (self.process.poll() is None)
            if proc_alive:
                return {
                    "n_ctx": self.active_ctx_size,
                    "model_type": self.active_model_type,
                    "model_path": str(self.active_model_path or ""),
                    "lora_path": str(self.active_lora_path or ""),
                    "external": False,
                }

        from urllib.parse import urlparse
        parsed = urlparse(self.server_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 8088

        if not self.is_port_bound(port=port, host=host):
            return {"n_ctx": 0, "model_type": None, "model_path": "", "lora_path": None, "external": True}

        now = time.time()
        if (
            not force_refresh
            and (now - float(self._external_probe_cache.get("ts") or 0.0)) < 15.0
            and int(self._external_probe_cache.get("n_ctx") or 0) > 0
        ):
            return dict(self._external_probe_cache)

        n_ctx = 0
        model_path = ""
        lora_path: Optional[str] = None
        try:
            with httpx.Client(timeout=timeout, headers={"Connection": "close"}) as client:
                r_props = client.get(f"{self.server_url}/props")
                if r_props.status_code == 200:
                    pdata = r_props.json()
                    if isinstance(pdata, dict):
                        dgs = pdata.get("default_generation_settings") or {}
                        raw_ctx = dgs.get("n_ctx") if isinstance(dgs, dict) else None
                        if raw_ctx is None:
                            raw_ctx = pdata.get("n_ctx")
                        if isinstance(raw_ctx, (int, float)) and int(raw_ctx) > 0:
                            n_ctx = int(raw_ctx)
                        model_path = str(pdata.get("model_path") or pdata.get("model_alias") or "")

                if n_ctx <= 0:
                    r_slots = client.get(f"{self.server_url}/slots")
                    if r_slots.status_code == 200:
                        sdata = r_slots.json()
                        if isinstance(sdata, list) and sdata and isinstance(sdata[0], dict):
                            slot_ctx = sdata[0].get("n_ctx")
                            if isinstance(slot_ctx, (int, float)) and int(slot_ctx) > 0:
                                n_ctx = int(slot_ctx)

                r_lora = client.get(f"{self.server_url}/lora-adapters")
                if r_lora.status_code == 200:
                    ldata = r_lora.json()
                    if isinstance(ldata, list):
                        active_loras = [
                            str(item.get("path") or "")
                            for item in ldata
                            if isinstance(item, dict) and item.get("path") and float(item.get("scale", 1.0) or 0.0) > 0.0
                        ]
                        lora_path = active_loras[0] if active_loras else ""
        except Exception:
            pass

        detected_type = None
        for probe_path in (model_path, lora_path or ""):
            if probe_path:
                fname = Path(probe_path).name.lower()
                if "7b" in fname:
                    detected_type = "7b"
                    break
                if "3b" in fname:
                    detected_type = "3b"
                    break

        if detected_type:
            self.active_model_type = detected_type
        if lora_path is not None:
            self.active_lora_path = Path(lora_path) if lora_path else None

        result = {
            "ts": now,
            "n_ctx": n_ctx,
            "model_type": detected_type,
            "model_path": model_path,
            "lora_path": lora_path,
            "external": True,
        }
        if n_ctx > 0 or detected_type:
            self._external_probe_cache = dict(result)
        return result

    def get_running_context_size(self, default_ctx: int = 4096) -> int:
        """Lấy kích thước cửa sổ ngữ cảnh thực tế của llama-server (ví dụ 8192 khi chạy qua start_all.bat)."""
        info = self.inspect_running_server()
        n_ctx = int(info.get("n_ctx") or 0)
        return n_ctx if n_ctx >= 512 else default_ctx

    def start_daemon(
        self,
        model_type: str = "3b",
        threads: int = 6,
        ctx_size: int = 8192,
        force_restart: bool = False,
        lora_path_override: Optional[Union[str, Path]] = None,
        model_path_override: Optional[Union[str, Path]] = None,
        n_gpu_layers: Optional[int] = None,
    ) -> bool:
        """
        Khởi chạy daemon llama-server.exe ngầm (Thread-safe qua RLock chống race condition đa tab).
        - Nếu force_restart=True, dừng/giải phóng port 8088 trước khi nạp weights mới.
        - Hỗ trợ lora_path_override / model_path_override để đánh giá candidate staging GGUF.
        - Tự động gắn -ngl khi phát hiện CUDA DLL trong engine/serving/bin/.
        """
        with self._lock:
            return self._start_daemon_unlocked(
                model_type=model_type,
                threads=threads,
                ctx_size=ctx_size,
                force_restart=force_restart,
                lora_path_override=lora_path_override,
                model_path_override=model_path_override,
                n_gpu_layers=n_gpu_layers,
            )

    def _start_daemon_unlocked(
        self,
        model_type: str = "3b",
        threads: int = 6,
        ctx_size: int = 8192,
        force_restart: bool = False,
        lora_path_override: Optional[Union[str, Path]] = None,
        model_path_override: Optional[Union[str, Path]] = None,
        n_gpu_layers: Optional[int] = None,
    ) -> bool:
        # Kiểm tra tệp override trước khi dò cổng hay gắn vào tiến trình khác
        if model_path_override is not None and not Path(model_path_override).exists():
            logger.error("Không tìm thấy model_path_override: %s", model_path_override)
            return False
        if lora_path_override is not None and not Path(lora_path_override).exists():
            logger.error("Không tìm thấy lora_path_override: %s", lora_path_override)
            return False

        env_ctx = os.getenv("VIETLAW_CTX_SIZE")
        if env_ctx and env_ctx.strip().isdigit() and ctx_size == 8192:
            ctx_size = max(2048, int(env_ctx.strip()))

        base_preferred_port = self._extract_port(self._base_server_url or DEFAULT_URL, fallback=8088)
        if force_restart:
            prev_port = self.active_port or base_preferred_port
            logger.info("force_restart=True: dừng daemon hiện tại và giải phóng port %d trước khi khởi chạy.", prev_port)
            self.stop_daemon(force_kill_port=True)
            for _ in range(15):
                if not self.is_port_bound(port=prev_port) and self.is_port_bindable(port=prev_port):
                    break
                time.sleep(0.1)

        if not force_restart and self.is_healthy_sync():
            logger.info("llama-server đã chạy sẵn tại %s.", self.server_url)
            ext = self.inspect_running_server(force_refresh=True)
            if not ext.get("model_type"):
                self.active_model_type = self._canonical_model_type(model_type)
            return True

        # Nếu port hiện hành đang được bind (ví dụ llama-server đang nạp weights từ script ngoài), chờ tối đa 15s
        check_port = self.active_port or base_preferred_port
        if not force_restart and self.is_port_bound(port=check_port):
            logger.info("Port %d đang bận, chờ llama-server phản hồi /health...", check_port)
            for _ in range(30):
                time.sleep(0.5)
                if self.is_healthy_sync(timeout=0.5):
                    logger.info("llama-server bên ngoài đã sẵn sàng.")
                    ext = self.inspect_running_server(force_refresh=True)
                    if not ext.get("model_type"):
                        self.active_model_type = self._canonical_model_type(model_type)
                    return True
            logger.warning("Port %d đang bị chiếm giữ nhưng không phản hồi HTTP 200 OK.", check_port)

        server_bin = self.get_server_bin()
        if not server_bin:
            logger.error("Không tìm thấy llama-server.exe trong %s hoặc PATH.", BIN_DIR)
            return False

        active_model_path: Optional[Path] = None
        active_lora_path: Optional[Path] = None
        display_name = model_type
        resolved_spec_type = self._canonical_model_type(model_type)

        if model_path_override is not None:
            cand_model = Path(model_path_override)
            if not cand_model.exists():
                logger.error("Không tìm thấy model_path_override: %s", cand_model)
                return False
            active_model_path = cand_model
            resolved_spec_type = self._canonical_model_type(cand_model.name, fallback=resolved_spec_type)
            display_name = f"Candidate ({cand_model.name})"
            if lora_path_override is not None:
                cand_lora = Path(lora_path_override)
                if not cand_lora.exists():
                    logger.error("Không tìm thấy lora_path_override: %s", cand_lora)
                    return False
                active_lora_path = cand_lora
        elif lora_path_override is not None:
            cand_lora = Path(lora_path_override)
            if not cand_lora.exists():
                logger.error("Không tìm thấy lora_path_override: %s", cand_lora)
                return False
            # Ưu tiên Base GGUF khi chạy candidate Native LoRA để tránh double-apply lên bản merged
            mt_lower = (model_type or "3b").lower()
            if "7b" in mt_lower:
                base_cand = self.resolve_model_file(MODELS_DIR / "qwen2.5-7b-instruct-q4_k_m.gguf", ["*7b*instruct*.gguf"], exclude_substr=["lora", "vietlaw"])
            else:
                base_cand = self.resolve_model_file(MODELS_DIR / "qwen2.5-3b-instruct-q4_k_m.gguf", ["*3b*instruct*.gguf"], exclude_substr=["lora", "vietlaw"])
            if base_cand and base_cand.exists():
                active_model_path = base_cand
            else:
                spec = self.get_model_spec(model_type)
                if not spec["is_ready"] or not spec["model_path"] or not spec["model_path"].exists():
                    logger.error("Không tìm thấy Base/Model GGUF khả dụng cho %s khi gắn LoRA override.", model_type)
                    return False
                active_model_path = spec["model_path"]
            resolved_spec_type = self._canonical_model_type(active_model_path.name, fallback=resolved_spec_type)
            active_lora_path = cand_lora
            display_name = f"{active_model_path.name} + {cand_lora.name}"
        else:
            spec = self.get_model_spec(model_type)
            if not spec["is_ready"] or not spec["model_path"] or not spec["model_path"].exists():
                logger.error("Không tìm thấy model GGUF khả dụng cho %s.", model_type)
                return False
            active_model_path = spec["model_path"]
            active_lora_path = spec.get("lora_path")
            display_name = spec["display_name"]
            resolved_spec_type = self._canonical_model_type(spec.get("model_type"), fallback=resolved_spec_type)

        ngl = self.resolve_gpu_layers(model_type=resolved_spec_type, n_gpu_layers=n_gpu_layers, server_bin=server_bin)
        if (
            ngl > 0
            and n_gpu_layers is None
            and not os.getenv("VIETLAW_NGL")
            and "7b" in (resolved_spec_type or "").lower()
            and server_bin.exists()
            and server_bin.stat().st_size > 100_000
        ):
            adapted_ngl = self._adapt_ngl_to_free_vram(resolved_spec_type, ngl)
            if adapted_ngl != ngl:
                logger.info(
                    "Tự điều chỉnh -ngl (%s) từ %d xuống %d theo VRAM trống để tránh tràn Shared RAM PCIe.",
                    resolved_spec_type,
                    ngl,
                    adapted_ngl,
                )
                ngl = adapted_ngl
        # Trong llama-server, -c là tổng KV cache chia đều cho -np slot (n_ctx_per_slot = -c / -np).
        # Nhân ctx_size * parallel_slots để mỗi slot thực tế đều đạt đúng ctx_size (8192 tokens/slot).
        parallel_slots = 1 if resolved_spec_type == "7b" else 2
        total_kv_ctx = ctx_size * parallel_slots

        # Chống dual-daemon VRAM explosion: dọn sạch mọi llama-server.exe ngoại lai trên 8088..8098 trước khi cấp cổng
        if server_bin.exists() and server_bin.stat().st_size > 100_000:
            self._kill_llama_servers_across_ports(base_preferred_port, base_preferred_port + 10)
        target_port = self.find_available_port(preferred_port=base_preferred_port, host="127.0.0.1", max_offset=10)
        if target_port != base_preferred_port:
            logger.warning(
                "Port %d đang kẹt TIME_WAIT/WSAEADDRINUSE; tự động cấp phát cổng động sạch %d.",
                base_preferred_port,
                target_port,
            )
        self.active_port = target_port
        self.server_url = f"http://127.0.0.1:{target_port}"

        cmd = [
            str(server_bin),
            "-m", str(active_model_path),
            "--port", str(target_port),
            "-c", str(total_kv_ctx),
            "-np", str(parallel_slots),
            "-t", str(threads),
            "--host", "127.0.0.1"
        ]
        if ngl > 0:
            logger.info("Phát hiện hỗ trợ GPU offload: gắn -ngl %d", ngl)
            cmd.extend(["-ngl", str(ngl)])
        if active_lora_path and active_lora_path.exists():
            logger.info("Kích hoạt Native LoRA Adapter: %s", active_lora_path)
            cmd.extend(["--lora", str(active_lora_path)])

        logger.info("Đang kích hoạt daemon llama-server (%s): %s", display_name, " ".join(cmd))
        try:
            # Chạy subprocess nền không chặn console
            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NO_WINDOW

            log_dir = BASE_DIR / "serving" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            if self._log_file and not self._log_file.closed:
                self._log_file.close()
            self._log_file = open(log_dir / "llama_server.log", "a", encoding="utf-8")

            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=self._log_file,
                creationflags=flags
            )
            self.active_model_type = resolved_spec_type
            self.active_ctx_size = ctx_size
            self.active_model_path = active_model_path
            self.active_lora_path = active_lora_path
            self._external_probe_cache = {"ts": 0.0, "n_ctx": 0, "model_type": None, "model_path": "", "lora_path": None}

            # Chờ server sẵn sàng (tối đa 15 giây), thoát sớm nếu tiến trình chết
            for _ in range(30):
                time.sleep(0.5)
                if self.process.poll() is not None:
                    logger.error("llama-server đã thoát sớm với mã lỗi: %s", self.process.poll())
                    self.process = None
                    return False
                if self.is_healthy_sync(timeout=0.5):
                    logger.info("Daemon llama-server khởi động thành công (PID: %d).", self.process.pid)
                    return True

            logger.warning("Đã spawn llama-server nhưng chưa kịp phản hồi /health trong 15s.")
            return False
        except Exception as e:
            logger.error("Lỗi khi spawn daemon llama-server: %s", e)
            return False

    def _kill_llama_servers_across_ports(self, start_port: int = 8088, end_port: int = 8098) -> int:
        """Quét và dọn dẹp mọi tiến trình llama-server.exe ngoại lai đang chiếm giữ dải cổng 8088..8098."""
        killed_count = 0
        try:
            if sys.platform == "win32":
                # Kiểm tra nhanh qua tasklist tránh tốn thời gian gọi PowerShell nếu không có llama-server.exe nào
                tl = subprocess.run(
                    ["tasklist", "/FI", "IMAGENAME eq llama-server.exe", "/NH"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if "llama-server.exe" not in (tl.stdout or "").lower():
                    return 0

                ps_cmd = (
                    f"$ports = {int(start_port)}..{int(end_port)}; "
                    "$pids = New-Object System.Collections.Generic.HashSet[int]; "
                    "try { "
                    "  Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
                    "    Where-Object { $ports -contains $_.LocalPort } | "
                    "    ForEach-Object { [void]$pids.Add([int]$_.OwningProcess) } "
                    "} catch {}; "
                    "Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" -ErrorAction SilentlyContinue | ForEach-Object { "
                    "  $cmd = [string]$_.CommandLine; "
                    "  $matchPort = $false; "
                    "  foreach ($p in $ports) { if ($cmd -match \"--port\\s+$p(\\D|$)\") { $matchPort = $true; break } } "
                    "  if ($pids.Contains([int]$_.ProcessId) -or $matchPort -or ($cmd -match '127\\.0\\.0\\.1')) { "
                    "    try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; Write-Output $_.ProcessId } catch {} "
                    "  } "
                    "}"
                )
                ps_res = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps_cmd],
                    capture_output=True,
                    text=True,
                    timeout=6,
                )
                for line in (ps_res.stdout or "").splitlines():
                    if line.strip().isdigit():
                        killed_count += 1
                        logger.info("Đã dọn dẹp llama-server.exe ngoại lai PID %s trên dải cổng %d..%d", line.strip(), start_port, end_port)
                if killed_count > 0:
                    time.sleep(0.35)
            else:
                for p in range(start_port, end_port + 1):
                    self._kill_process_on_port(p)
        except Exception as e:
            logger.debug(f"Quét dọn llama-server.exe trên {start_port}..{end_port}: {e}")
        return killed_count

    def _kill_process_on_port(self, port: int = 8088):
        """Dọn dẹp tiến trình zombie đang chiếm giữ port chỉ định (Khắc phục A4)."""
        try:
            if sys.platform == "win32":
                pids = set()
                try:
                    ps_cmd = (
                        f"$pids = @(); "
                        f"Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | "
                        f"ForEach-Object {{ $pids += $_.OwningProcess }}; "
                        f"Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" -ErrorAction SilentlyContinue | "
                        f"Where-Object {{ $_.CommandLine -match '--port\\s+{int(port)}(\\D|$)' }} | "
                        f"ForEach-Object {{ $pids += $_.ProcessId }}; "
                        f"$pids | Select-Object -Unique"
                    )
                    ps_res = subprocess.run(
                        ["powershell", "-NoProfile", "-Command", ps_cmd],
                        capture_output=True,
                        text=True,
                        timeout=4,
                    )
                    for line in (ps_res.stdout or "").splitlines():
                        val = line.strip()
                        if val.isdigit() and val != "0":
                            pids.add(val)
                except Exception:
                    pass

                if not pids:
                    res = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=3)
                    for line in res.stdout.splitlines():
                        if f":{port} " in line and "LISTENING" in line:
                            parts = line.strip().split()
                            if parts:
                                pids.add(parts[-1])

                for pid in pids:
                    if pid and pid != "0":
                        logger.info("Dọn dẹp Zombie PID %s trên cổng %d", pid, port)
                        subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, timeout=3)
            else:
                subprocess.run(f"fuser -k {port}/tcp", shell=True, capture_output=True, timeout=3)
        except Exception as e:
            logger.debug(f"Quét dọn port {port}: {e}")

    def stop_daemon(self, force_kill_port: bool = False):
        """Dừng tiến trình daemon llama-server và giải phóng port nếu được yêu cầu."""
        with self._lock:
            target_kill_port = self.active_port or 8088
            if self.process:
                logger.info("Đang dừng daemon llama-server (PID: %d)...", self.process.pid)
                try:
                    self.process.terminate()
                    self.process.wait(timeout=3.0)
                except Exception:
                    try:
                        self.process.kill()
                    except Exception:
                        pass
                self.process = None
                self.active_model_path = None
                self.active_lora_path = None
                self._kill_process_on_port(target_kill_port)
                self._kill_llama_servers_across_ports(8088, 8098)
            elif force_kill_port:
                # Chỉ dọn dẹp port khi được yêu cầu cưỡng chế (ví dụ khi gọi switch_model hoặc /model/stop)
                self.active_model_path = None
                self.active_lora_path = None
                self._kill_process_on_port(target_kill_port)
                self._kill_llama_servers_across_ports(8088, 8098)
            if self._log_file and not self._log_file.closed:
                try:
                    self._log_file.close()
                except Exception:
                    pass
                self._log_file = None
            self._external_probe_cache = {"ts": 0.0, "n_ctx": 0, "model_type": None, "model_path": "", "lora_path": None}

    def switch_model(
        self,
        target_model: str,
        force_restart: bool = False,
        lora_path_override: Optional[Union[str, Path]] = None,
        model_path_override: Optional[Union[str, Path]] = None,
        n_gpu_layers: Optional[int] = None,
    ) -> bool:
        """Chuyển đổi nóng giữa mô hình 3B, 7B, Native LoRA hoặc candidate staging GGUF."""
        with self._lock:
            target_model = target_model.lower()
            if target_model not in ["3b", "7b", "native_lora", "3b_lora", "7b_lora", "lora"]:
                return False

            spec = None
            if model_path_override is not None:
                if not Path(model_path_override).exists():
                    logger.error("Candidate model_path_override không tồn tại: %s", model_path_override)
                    return False
            elif lora_path_override is not None:
                if not Path(lora_path_override).exists():
                    logger.error("Candidate lora_path_override không tồn tại: %s", lora_path_override)
                    return False
            else:
                spec = self.get_model_spec(target_model)
                if not spec["is_ready"]:
                    logger.error("Không tìm thấy tệp mô hình GGUF khả dụng cho %s. Từ chối switch.", target_model)
                    return False

            canonical_target = self._canonical_model_type(
                spec.get("model_type") if isinstance(spec, dict) else target_model,
                fallback=self._canonical_model_type(target_model),
            )
            explicit_lora_requested = target_model in ("3b_lora", "7b_lora", "native_lora", "lora")
            expected_lora = spec.get("lora_path") if isinstance(spec, dict) else lora_path_override

            if (
                not force_restart
                and lora_path_override is None
                and model_path_override is None
                and self.is_healthy_sync()
            ):
                if self.process is not None:
                    if canonical_target == self.active_model_type and self.active_lora_path == expected_lora:
                        return True
                else:
                    ext_info = self.inspect_running_server(force_refresh=True)
                    ext_type = ext_info.get("model_type") or self.active_model_type
                    ext_lora = ext_info.get("lora_path")
                    if ext_type == canonical_target:
                        if ext_lora is None and not explicit_lora_requested:
                            self.active_model_type = canonical_target
                            return True
                        if ext_lora is not None:
                            exp_lora_name = Path(expected_lora).name.lower() if expected_lora else ""
                            act_lora_name = Path(ext_lora).name.lower() if ext_lora else ""
                            if exp_lora_name == act_lora_name:
                                self.active_model_type = canonical_target
                                return True

            logger.info("Đang chuyển đổi/khởi động lại mô hình sang: %s (force_restart=%s)", target_model, force_restart)
            self.stop_daemon(force_kill_port=True)
            return self.start_daemon(
                model_type=target_model,
                force_restart=True,
                lora_path_override=lora_path_override,
                model_path_override=model_path_override,
                n_gpu_layers=n_gpu_layers,
            )


daemon_manager = DaemonManager()

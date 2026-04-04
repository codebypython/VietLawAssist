"""
VietLawAssist Unified — Model Control Endpoint (/api/v1/model)
===============================================================
Cung cấp API kiểm tra trạng thái và chuyển đổi mô hình (3B Lite vs 7B Pro)
cho Dynamic Model Switcher trên UI Header.
"""

import os
import asyncio
from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from engine.app.services.daemon_manager import daemon_manager

router = APIRouter()


class SwitchModelRequest(BaseModel):
    model_type: str = Field(..., description="'3b', '7b', 'native_lora', '3b_lora', hoặc '7b_lora'")


class WakeModelRequest(BaseModel):
    model_type: Optional[str] = Field("3b", description="Mô hình ưu tiên khởi chạy ('3b' mặc định ổn định cục bộ)")


@router.get("/model/status")
async def get_model_status():
    """Lấy trạng thái mô hình hiện tại và khả năng sẵn sàng của server."""
    is_healthy = await daemon_manager.is_healthy_async()
    running_ctx_size = None
    if is_healthy:
        running_ctx_size = await asyncio.to_thread(daemon_manager.get_running_context_size)
    bin_available = daemon_manager.get_server_bin() is not None
    spec_3b = daemon_manager.get_model_spec("3b")
    spec_7b = daemon_manager.get_model_spec("7b")
    spec_lora = daemon_manager.get_model_spec("native_lora")

    has_3b = spec_3b["is_ready"]
    has_7b = spec_7b["is_ready"]
    has_lora = spec_lora["is_ready"]

    from engine.app.services.daemon_manager import DEFAULT_3B_LORA, DEFAULT_7B_LORA

    has_7b_lora_file = bool(spec_7b.get("lora_path")) or DEFAULT_7B_LORA.exists()
    if has_7b:
        if spec_7b["mode"] == "native_lora":
            placement_guide_7b = (
                f"Trọng số 7B Native LoRA đã sẵn sàng trên ổ đĩa ({spec_7b['file_name']}). "
                "Khuyến nghị giữ 3B làm cấu hình mặc định cục bộ và kích hoạt 7B khi triển khai Cloud GPU Internet."
            )
        else:
            placement_guide_7b = (
                f"Trọng số mô hình 7B đã sẵn sàng trên ổ đĩa ({spec_7b['file_name']}). "
                "Khuyến nghị kích hoạt trên máy trạm RAM >= 16GB hoặc hạ tầng Cloud GPU."
            )
    elif has_7b_lora_file:
        placement_guide_7b = (
            "Đã có sẵn LoRA Adapter 'vietlaw_lora_7b.gguf'. "
            "Chỉ cần tải thêm Base GGUF bằng lệnh: python academic_governance/scripts/download_base_gguf.py --model 7b"
        )
    else:
        placement_guide_7b = (
            "Hỗ trợ 2 phương án: (1) Đặt tệp đơn qwen2.5-7b-vietlaw-q4_k_m.gguf hoặc "
            "(2) Đặt tệp base qwen2.5-7b-instruct-q4_k_m.gguf kèm tệp adapter vietlaw_lora_7b.gguf "
            "vào thư mục engine/serving/models/."
        )

    deployment_tier = os.getenv("VIETLAW_DEPLOYMENT_TIER", "local_edge")
    return {
        "active_model": daemon_manager.active_model_type,
        "active_port": daemon_manager.active_port,
        "server_url": daemon_manager.server_url,
        "is_server_online": is_healthy,
        "running_ctx_size": running_ctx_size,
        "server_bin_available": bin_available,
        "deployment_tier": deployment_tier,
        "recommended_default": "7b" if deployment_tier == "cloud_gpu" else "3b",
        "cuda_available": daemon_manager.detect_cuda_support(),
        "active_lora": daemon_manager.active_lora_path.name if (is_healthy and daemon_manager.active_lora_path) else None,
        "available_models": {
            "3b": {
                "name": spec_3b["display_name"],
                "file_exists": has_3b,
                "mode": spec_3b["mode"],
                "ram_required": "~2.5 GB RAM / CPU Pure",
                "recommended_for": "Laptop phổ thông, phản hồi siêu tốc",
                "device": "CPU / Edge",
                "file_name": spec_3b["file_name"],
                "status": "Ready" if has_3b else "Missing",
                "lora_adapter_exists": DEFAULT_3B_LORA.exists(),
                "lora_adapter_name": DEFAULT_3B_LORA.name if DEFAULT_3B_LORA.exists() else None,
            },
            "7b": {
                "name": spec_7b["display_name"],
                "file_exists": has_7b,
                "mode": spec_7b["mode"],
                "ram_required": "~6 GB RAM hoặc 5.5 GB VRAM GPU",
                "recommended_for": "Máy trạm RAM >= 16GB, lý luận logic đa tầng",
                "device": "Workstation / GPU",
                "file_name": spec_7b["file_name"],
                "status": "Ready" if has_7b else "Weights Required",
                "lora_adapter_exists": has_7b_lora_file,
                "lora_adapter_name": (
                    spec_7b["lora_path"].name
                    if spec_7b.get("lora_path")
                    else (DEFAULT_7B_LORA.name if DEFAULT_7B_LORA.exists() else None)
                ),
                "placement_guide": placement_guide_7b,
            },
            "native_lora": {
                "name": spec_lora["display_name"],
                "file_exists": has_lora,
                "mode": spec_lora["mode"],
                "status": "Ready" if has_lora else ("Base GGUF Required" if (DEFAULT_3B_LORA.exists() or DEFAULT_7B_LORA.exists()) else "Missing"),
                "file_name": spec_lora["file_name"]
            }
        }
    }


@router.post("/model/switch")
async def switch_model(req: SwitchModelRequest):
    """
    Chuyển đổi nóng mô hình suy luận (Hỗ trợ cả Pre-merged và Modular Native LoRA).
    Chạy trong threadpool tránh block asyncio event loop (Khắc phục A2).
    Từ chối chuyển đổi và trả về 404 nếu mô hình không tồn tại (Khắc phục A3).
    """
    target = req.model_type.lower()
    valid_targets = ["3b", "7b", "native_lora", "3b_lora", "7b_lora", "lora"]
    if target not in valid_targets:
        raise HTTPException(status_code=400, detail=f"Chỉ hỗ trợ {valid_targets}.")

    spec = daemon_manager.get_model_spec(target)
    if not spec["is_ready"]:
        raise HTTPException(
            status_code=404,
            detail=f"Tệp mô hình GGUF {target.upper()} chưa sẵn sàng trên ổ đĩa ({spec['file_name']}). Vui lòng tải về trước khi kích hoạt."
        )

    success = await asyncio.to_thread(daemon_manager.switch_model, target)
    return {
        "success": success,
        "active_model": daemon_manager.active_model_type,
        "active_port": daemon_manager.active_port,
        "server_url": daemon_manager.server_url,
        "is_server_online": await daemon_manager.is_healthy_async(),
        "message": f"Chuyển đổi sang mô hình {target.upper()} {'thành công' if success else 'thất bại'} (Cổng {daemon_manager.active_port})."
    }


@router.post("/model/wake")
async def wake_model_daemon(req: WakeModelRequest = WakeModelRequest()):
    """Khởi động động cơ GGUF llama-server cục bộ (mặc định 3B để bảo đảm ổn định)."""
    target = (req.model_type or "3b").lower().strip()
    valid_targets = ["3b", "7b", "native_lora", "3b_lora", "7b_lora", "lora"]
    if target not in valid_targets:
        raise HTTPException(status_code=400, detail=f"Chỉ hỗ trợ {valid_targets}.")

    spec = daemon_manager.get_model_spec(target)
    if not spec["is_ready"]:
        raise HTTPException(
            status_code=404,
            detail=f"Tệp mô hình GGUF {target.upper()} chưa sẵn sàng trên ổ đĩa ({spec['file_name']})."
        )

    success = await asyncio.to_thread(daemon_manager.start_daemon, target)
    online = await daemon_manager.is_healthy_async()
    return {
        "success": bool(success and online),
        "active_model": daemon_manager.active_model_type,
        "active_port": daemon_manager.active_port,
        "server_url": daemon_manager.server_url,
        "is_server_online": online,
        "message": (
            f"Động cơ GGUF {target.upper()} đã sẵn sàng tại cổng {daemon_manager.active_port}."
            if (success and online)
            else f"Không thể khởi động động cơ GGUF {target.upper()}; hệ thống tiếp tục vận hành an toàn bằng Bộ giải Tất định & Pháp điển."
        ),
    }


@router.post("/model/stop")
async def stop_model_daemon():
    """Dừng tiến trình llama-server (kể cả daemon khởi chạy ngoài qua start_all.bat) để giải phóng RAM cục bộ."""
    await asyncio.to_thread(daemon_manager.stop_daemon, True)
    online = await daemon_manager.is_healthy_async()
    return {
        "stopped": not online,
        "active_model": daemon_manager.active_model_type,
        "is_server_online": online,
    }

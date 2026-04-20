"""
VietLawAssist Unified — Student Usage Quota & Rate Limit Manager (quota_manager.py)
===================================================================================
Kiểm soát lưu lượng truy vấn của sinh viên (Student Usage & Fair-Share Quota):
- Phòng chống nghẽn daemon llama-server local khi sinh viên ồ ạt ôn thi cuối kỳ.
- Quản lý theo 2 ngưỡng:
  + Per-minute Rate Limit: Mặc định 30 requests/phút (chống spam/DDoS).
  + Daily Student Quota: Mặc định 200 requests/ngày trên mỗi session/IP.
- Chuẩn hóa HTTP Headers RFC 6585 / IETF RateLimit:
  + X-RateLimit-Limit
  + X-RateLimit-Remaining
  + X-RateLimit-Reset
  + Retry-After (khi bị HTTP 429 Too Many Requests)
- Tích hợp Telemetry theo dõi số phiên hoạt động và phân bổ tải.
"""

import os
import time
import threading
from typing import Optional
from collections import defaultdict
from fastapi import Request, HTTPException, status


class QuotaManager:
    """Quản lý hạn mức sử dụng và điều tiết tần suất truy cập."""

    def __init__(
        self,
        default_rpm: int = 30,
        default_rpd: int = 200,
        enabled: Optional[bool] = None,
    ):
        env_rpm = os.getenv("VIETLAW_RPM_LIMIT")
        env_rpd = os.getenv("VIETLAW_RPD_LIMIT")
        env_enabled = os.getenv("VIETLAW_RATE_LIMIT_ENABLED")

        self.rpm_limit = int(env_rpm) if env_rpm and env_rpm.isdigit() else default_rpm
        self.rpd_limit = int(env_rpd) if env_rpd and env_rpd.isdigit() else default_rpd
        self.enabled = (
            (env_enabled not in ["0", "false", "False", "no"])
            if env_enabled is not None
            else (enabled if enabled is not None else True)
        )

        self._lock = threading.Lock()
        # client_id -> list of timestamps
        self._minute_requests: dict[str, list[float]] = defaultdict(list)
        self._day_requests: dict[str, list[float]] = defaultdict(list)

        # Telemetry metrics
        self.total_requests: int = 0
        self.total_throttled: int = 0
        self.active_sessions: set[str] = set()

    def reset(self):
        """Xóa sạch bộ nhớ đếm (phục vụ kiểm thử unit test)."""
        with self._lock:
            self._minute_requests.clear()
            self._day_requests.clear()
            self.total_requests = 0
            self.total_throttled = 0
            self.active_sessions.clear()

    def _cleanup_old_records(self, client_id: str, now: float):
        """Loại bỏ các mốc thời gian ngoài cửa sổ trượt và giải phóng bộ nhớ cho client đã hết hạn."""
        minute_window = now - 60.0
        day_window = now - 86400.0

        if client_id in self._minute_requests:
            cleaned_m = [
                t for t in self._minute_requests[client_id] if t > minute_window
            ]
            if cleaned_m:
                self._minute_requests[client_id] = cleaned_m
            else:
                del self._minute_requests[client_id]

        if client_id in self._day_requests:
            cleaned_d = [
                t for t in self._day_requests[client_id] if t > day_window
            ]
            if cleaned_d:
                self._day_requests[client_id] = cleaned_d
            else:
                del self._day_requests[client_id]

        # Thu dọn định kỳ chống phình bộ nhớ khi có nhiều client ngẫu nhiên
        if self.total_requests % 100 == 0:
            stale_day_clients = [
                cid for cid, reqs in self._day_requests.items()
                if not reqs or reqs[-1] <= day_window
            ]
            for cid in stale_day_clients:
                self._day_requests.pop(cid, None)

            stale_min_clients = [
                cid for cid, reqs in self._minute_requests.items()
                if not reqs or reqs[-1] <= minute_window
            ]
            for cid in stale_min_clients:
                self._minute_requests.pop(cid, None)

    def check_and_consume(self, client_id: str) -> tuple[bool, dict]:
        """
        Kiểm tra và trừ hạn mức sử dụng của client_id:
        Returns:
            (is_allowed: bool, info: dict)
        """
        if not self.enabled:
            return True, {
                "allowed": True,
                "limit_minute": self.rpm_limit,
                "remaining_minute": self.rpm_limit,
                "reset_minute": 0,
                "limit_day": self.rpd_limit,
                "remaining_day": self.rpd_limit,
                "retry_after": 0,
            }

        now = time.time()
        with self._lock:
            self.total_requests += 1
            self.active_sessions.add(client_id)
            self._cleanup_old_records(client_id, now)

            minute_list = self._minute_requests[client_id]
            day_list = self._day_requests[client_id]

            # 1. Kiểm tra giới hạn theo phút
            if len(minute_list) >= self.rpm_limit:
                self.total_throttled += 1
                oldest_in_minute = minute_list[0]
                retry_after = max(1, int(60.0 - (now - oldest_in_minute)))
                return False, {
                    "allowed": False,
                    "reason": "MINUTE_RATE_LIMIT_EXCEEDED",
                    "limit_minute": self.rpm_limit,
                    "remaining_minute": 0,
                    "reset_minute": retry_after,
                    "limit_day": self.rpd_limit,
                    "remaining_day": max(0, self.rpd_limit - len(day_list)),
                    "retry_after": retry_after,
                }

            # 2. Kiểm tra giới hạn theo ngày
            if len(day_list) >= self.rpd_limit:
                self.total_throttled += 1
                oldest_in_day = day_list[0]
                retry_after = max(1, int(86400.0 - (now - oldest_in_day)))
                return False, {
                    "allowed": False,
                    "reason": "DAILY_QUOTA_EXCEEDED",
                    "limit_minute": self.rpm_limit,
                    "remaining_minute": max(0, self.rpm_limit - len(minute_list)),
                    "reset_minute": 0,
                    "limit_day": self.rpd_limit,
                    "remaining_day": 0,
                    "retry_after": retry_after,
                }

            # Ghi nhận request hợp lệ
            minute_list.append(now)
            day_list.append(now)

            remaining_min = max(0, self.rpm_limit - len(minute_list))
            remaining_day = max(0, self.rpd_limit - len(day_list))
            oldest_in_minute = minute_list[0]
            reset_min = max(0, int(60.0 - (now - oldest_in_minute)))

            return True, {
                "allowed": True,
                "limit_minute": self.rpm_limit,
                "remaining_minute": remaining_min,
                "reset_minute": reset_min,
                "limit_day": self.rpd_limit,
                "remaining_day": remaining_day,
                "retry_after": 0,
            }

    def get_telemetry_stats(self) -> dict:
        """Trả về thống kê sử dụng phục vụ /api/v1/telemetry."""
        with self._lock:
            # Lọc các session còn hoạt động thực chất trong 15 phút gần nhất
            now = time.time()
            cutoff = now - 900.0
            active_count = sum(
                1
                for timestamps in self._day_requests.values()
                if timestamps and timestamps[-1] > cutoff
            )
            return {
                "rate_limit_enabled": self.enabled,
                "rpm_limit": self.rpm_limit,
                "daily_limit": self.rpd_limit,
                "total_requests_processed": self.total_requests,
                "total_throttled_requests": self.total_throttled,
                "active_sessions_count": max(1 if self.total_requests > 0 else 0, active_count),
            }


quota_manager = QuotaManager()


def extract_client_identifier(request: Request, session_id: Optional[str] = None) -> str:
    """Xác định danh tính người dùng dựa trên session_id hoặc IP."""
    if session_id and session_id.strip() and session_id != "default_session":
        return f"sess_{session_id.strip()}"

    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        client_ip = forwarded.split(",")[0].strip()
    else:
        client_ip = request.client.host if request.client else "127.0.0.1"
    return f"ip_{client_ip}"


def enforce_student_quota(request: Request, session_id: Optional[str] = None) -> dict:
    """
    FastAPI dependency: Thẩm định hạn mức và ném HTTPException 429 nếu vượt ngưỡng.
    """
    client_id = extract_client_identifier(request, session_id)
    is_allowed, info = quota_manager.check_and_consume(client_id)

    if not is_allowed:
        headers = {
            "Retry-After": str(info.get("retry_after", 30)),
            "X-RateLimit-Limit": str(info.get("limit_minute", 30)),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(info.get("reset_minute", 30)),
        }
        detail_msg = (
            f"Bạn đã gửi quá nhiều yêu cầu liên tiếp ({info.get('reason')}). "
            f"Vui lòng chờ {info.get('retry_after', 30)} giây trước khi thử lại."
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail_msg,
            headers=headers,
        )

    return info

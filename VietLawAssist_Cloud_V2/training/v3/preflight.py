"""Validate a single-device isolated launch using environment and runtime observations."""

import re


class RuntimeConfigError(ValueError):
    """Training must stop before initializing a multi-device or unknown runtime."""


_DEVICE = re.compile(
    r"(?:[0-9]+|(?:GPU|MIG)-[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12})\Z"
)


def require_single_gpu(*, visible_devices: str | None, detected_count: int, world_size: int) -> None:
    if not isinstance(visible_devices, str) or not _DEVICE.fullmatch(visible_devices):
        raise RuntimeConfigError("CUDA_VISIBLE_DEVICES must explicitly select one device")
    if type(world_size) is not int or world_size != 1:
        raise RuntimeConfigError("training requires one Python process")
    if type(detected_count) is not int or detected_count != 1:
        raise RuntimeConfigError("training requires exactly one detected CUDA device")

"""Idempotently register team 3B/7B Multi-LoRA endpoints in Production `modal.Dict`.

Reads Bearer API key from environment variable (never printed or logged).

Usage:
  $env:TEAM_API_KEY = "..."
  python VietLawAssist_Cloud_V2/deploy/register_team_models.py ^
    --prod-profile kien1152005 ^
    --url-3b https://pre-train--vietlaw-team-3b.modal.run/v1 ^
    --url-7b https://pre-train--vietlaw-team-7b.modal.run/v1
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from VietLawAssist_Cloud_V2.backend.model_registry import RegisteredModelSpec, make_xml_4part_profile


def main() -> None:
    parser = argparse.ArgumentParser(description="Register Team 3B & 7B endpoints in Prod modal.Dict")
    parser.add_argument("--prod-profile", default="kien1152005")
    parser.add_argument("--config-dict", default="vietlaw-v32-admin-config")
    parser.add_argument("--url-3b", required=True, help="OpenAI-compatible /v1 URL for Team 3B")
    parser.add_argument("--url-7b", required=True, help="OpenAI-compatible /v1 URL for Team 7B")
    parser.add_argument("--api-key-env", default="TEAM_API_KEY", help="Env var holding TEAM_API_KEY")
    args = parser.parse_args()

    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Environment variable '{args.api_key_env}' is empty or missing.")

    os.environ["MODAL_PROFILE"] = args.prod_profile
    import modal

    cfg_dict = modal.Dict.from_name(args.config_dict, create_if_missing=True)
    existing = dict(cfg_dict.get("custom_models") or {})

    profile = make_xml_4part_profile()
    specs = [
        RegisteredModelSpec(
            id="team-pbl6e-3b",
            label="VietLaw 3B - beta",
            author="NhtPhmm56mm",
            base_model="Qwen/Qwen2.5-3B-Instruct",
            transport="openai_http",
            base_url=args.url_3b,
            served_model_name="pbl6e-3b",
            api_key=api_key,
            visibility="pro_admin",
            enabled=True,
            credit_cost=1,
            profile=profile,
            notes="Kaggle QLoRA SFT r=16 (2198 steps, XML <context> + 4 mục, max_seq=1536)",
        ),
        RegisteredModelSpec(
            id="team-thanh-7b",
            label="VietLaw 7B - beta",
            author="huybong",
            base_model="Qwen/Qwen2.5-7B-Instruct",
            transport="openai_http",
            base_url=args.url_7b,
            served_model_name="thanh-7b",
            api_key=api_key,
            visibility="pro_admin",
            enabled=True,
            credit_cost=1,
            profile=profile,
            notes="Kaggle QLoRA SFT r=16 (2243/2244 steps, XML <context> + 4 mục, max_seq=1536)",
        ),
    ]

    for spec in specs:
        existing[spec.id] = spec.model_dump()

    cfg_dict["custom_models"] = existing
    print(json.dumps([s.to_public_dict() for s in specs], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

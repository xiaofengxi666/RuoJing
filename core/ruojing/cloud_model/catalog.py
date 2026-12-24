"""ModelArts MaaS standard V2 models with documented function calling."""

import os

from pydantic import TypeAdapter

from . import ModelOffer
from ..model_policy import MAAS_FLASH

DEFAULT_MODEL = MAAS_FLASH

# https://support.huaweicloud.com/model-call-maas/model-call-019.html
MAAS_MODELS = {
    DEFAULT_MODEL: {"label": "DeepSeek V4.1 Flash 1017", "vision": True},
    "glm-5.4": {"label": "GLM-5.4", "vision": True},
    "glm-5.3": {"label": "GLM-5.3", "vision": False},
    "glm-5.2": {"label": "GLM-5.2", "vision": False},
    "glm.5.2-arkts-spark": {"label": "GLM-5.2-ArkTS-SPARK", "vision": False},
    "openpangu-2.1-pro": {"label": "华为盘古 2.1 Pro", "vision": False},
    "openpangu-2.0-pro": {"label": "华为盘古 2.0 Pro", "vision": False},
    "openpangu-2.0-flash": {"label": "华为盘古 2.0 Flash", "vision": False},
}


def canonical_model_id(model):
    # Older operator configs and creator sessions use a hyphen after "glm".
    return "glm.5.2-arkts-spark" if model == "glm-5.2-arkts-spark" else model


def offers_from_env() -> list[ModelOffer]:
    default = canonical_model_id(os.environ.get("RUOJING_MAAS_MODEL"))
    run_limit = int(os.environ["RUOJING_MAAS_RUN_LIMIT_POINTS"])
    max_output = int(os.environ.get("RUOJING_MAAS_MAX_OUTPUT_TOKENS", "8192"))
    configured = os.environ.get("RUOJING_MAAS_MODELS", "").strip()
    if not configured:
        model = default or DEFAULT_MODEL
        return [ModelOffer(model=model, **MAAS_MODELS.get(model, {}), max_output_tokens=max_output,
                           input_points_per_1k=int(os.environ["RUOJING_MAAS_INPUT_POINTS_PER_1K"]),
                           cached_points_per_1k=int(os.environ["RUOJING_MAAS_CACHED_POINTS_PER_1K"]),
                           output_points_per_1k=int(os.environ["RUOJING_MAAS_OUTPUT_POINTS_PER_1K"]),
                           run_limit_points=run_limit)]

    rows = TypeAdapter(list[dict]).validate_json(configured)
    if not 1 <= len(rows) <= len(MAAS_MODELS):
        raise ValueError("RUOJING_MAAS_MODELS 须配置至少一个 MaaS V2 模型")
    offers = {}
    for row in rows:
        model = canonical_model_id(row.get("model"))
        if not isinstance(model, str) or model not in MAAS_MODELS or model in offers:
            raise ValueError("RUOJING_MAAS_MODELS 的模型须来自 MaaS V2 目录且不能重复")
        offers[model] = ModelOffer.model_validate({"max_output_tokens": max_output, **row, "model": model,
                                                  **MAAS_MODELS[model], "run_limit_points": run_limit})
    default = default or (DEFAULT_MODEL if DEFAULT_MODEL in offers else next(iter(offers)))
    if default not in offers:
        raise ValueError("RUOJING_MAAS_MODEL 须指向已配置单价的模型")
    first = offers.pop(default)
    return [first, *offers.values()]

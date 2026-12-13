"""Validate and serialize the Web production files before one revision-checked write."""
import json
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from .game_production import ASSETS, DESIGN, TYPES, AssetManifest, GameDesign, data_file, validate_style
from .game_tuning import FILE as TUNING, GameTuning, parse_tuning
from .preview import ordinary_file

FILES = {"design": DESIGN, "assets": ASSETS, "tuning": TUNING, "style_en": "STYLE.md"}


class ProductionContract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    design: GameDesign | None = None
    tuning: GameTuning | None = None
    assets: AssetManifest | None = None
    style_en: str | None = Field(None, min_length=1, max_length=1024)
    _adjustments: list = PrivateAttr(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def normalize(cls, raw, validate):
        if not isinstance(raw, dict):
            return validate(raw)
        if not any(raw.get(key) is not None for key in FILES):
            raise ValueError("至少提供一份设计、调参、素材或英文画风")
        tuning = raw.get("tuning")
        if not isinstance(tuning, dict) or not isinstance(tuning.get("parameters"), list):
            return validate(raw)
        adjustments, parameters = [], []
        for index, original in enumerate(tuning["parameters"]):
            if not isinstance(original, dict):
                parameters.append(original)
                continue
            item = original.copy()
            parameters.append(item)
            low, step = item.get("min"), item.get("step")
            if not (type(low) in (int, float) and -1e6 <= low <= 1e6 and
                    type(step) in (int, float) and 1e-6 <= step <= 2e6):
                continue
            origin, increment = Decimal(str(low)), Decimal(str(step))
            for key in ("max", "value"):
                value = item.get(key)
                if type(value) not in (int, float) or not -1000001 <= value <= 1000001:
                    continue
                offset = (Decimal(str(value)) - origin) / increment
                nearest = offset.to_integral_value()
                if abs(offset - nearest) <= Decimal("1e-8"):
                    aligned = float(origin + nearest * increment)
                    if aligned != value:
                        adjustments.append(dict(field=f"tuning.parameters[{index}].{key}", before=value, after=aligned))
                        item[key] = aligned
        result = validate({**raw, "tuning": {**tuning, "parameters": parameters}})
        result._adjustments = adjustments
        return result

    def documents(self, root, policy):
        documents, inferred, pending = {}, {}, []
        design, tuning = self.design, self.tuning
        if design is not None or tuning is not None:
            if design is None and (root / DESIGN).exists():
                design = GameDesign.model_validate_json(data_file(root, DESIGN, 32768))
            if tuning is None and (root / TUNING).exists():
                tuning = parse_tuning(data_file(root, TUNING, 32768))
            if design is not None:
                if tuning is None:
                    pending.extend(design.tuning_ids)
                elif unknown := set(design.tuning_ids) - {param.id for param in tuning.parameters}:
                    raise ValueError("design.tuning_ids 引用了未知调参项：" + ", ".join(sorted(unknown)))
        manifest = self.assets
        if manifest is not None:
            for index, slot in enumerate(manifest.slots):
                try:
                    if not ordinary_file(root.resolve(), slot.path).stat().st_size:
                        raise ValueError("素材文件为空")
                except (ValueError, OSError) as exc:
                    raise ValueError(f"assets.slots[{index}].path ({slot.path})：{exc}") from exc
            defaults = {"image": "图片生成未启用，采用素材清单中已选的工程资源。",
                        "music": "音乐生成未启用，默认采用本地 WebAudio 配乐，局内试玩核验。",
                        "sfx": "音效生成未启用，默认采用本地 WebAudio 事件音，局内试玩核验。"}
            for kind in TYPES:
                if (policy is not None and not policy.get("capabilities", {}).get(kind)
                        and (kind == "image" or not policy.get("silent")) and kind not in manifest.fallbacks):
                    inferred[kind] = defaults[kind]
            manifest = manifest.model_copy(update={"fallbacks": {**manifest.fallbacks, **inferred}})
        for name, model in ((DESIGN, self.design), (TUNING, self.tuning), (ASSETS, manifest)):
            if model is not None:
                data = (json.dumps(model.model_dump(exclude_none=True), ensure_ascii=False, indent=2) + "\n").encode()
                if len(data) > 32768:
                    raise ValueError(f"{name} 超过 32 KiB")
                documents[name] = data
        if self.style_en is not None:
            data = (self.style_en.strip() + "\n").encode()
            validate_style(data)
            documents[FILES["style_en"]] = data
        return documents, dict(adjustments=self._adjustments, inferred_fallbacks=inferred, pending_tuning_ids=pending)

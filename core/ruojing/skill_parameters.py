"""Version-bound user input for a selected skill."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator


ParameterKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
OptionText = Annotated[str, Field(min_length=1, max_length=80)]


class SkillParameter(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: ParameterKey
    label: str = Field(min_length=1, max_length=80)
    options: list[OptionText] = Field(default_factory=list, max_length=20)

    @field_validator("options")
    @classmethod
    def distinct_options(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("技能参数的选项不能重复")
        return value


class SkillFormInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    skill_id: str = Field(min_length=1, max_length=160)
    version: int = Field(strict=True, ge=1)
    values: dict[ParameterKey, Annotated[str, Field(min_length=1, max_length=500)]] = Field(min_length=1, max_length=12)


def bind_skill_inputs(context, selected_ids, inputs):
    """Store values only on the skill version frozen by the normal selection rules."""
    skills = {item["id"]: item for item in context["skills"]}
    for raw in inputs:
        form = SkillFormInput.model_validate(raw)
        skill = skills.get(form.skill_id)
        if not skill or form.skill_id not in selected_ids:
            raise ValueError("请先选择适用于本次任务的技能，再填写参数")
        if skill["version"] != form.version:
            raise ValueError(f"「{skill['name']}」版本已变化，请刷新并核对参数")
        if "input_values" in skill:
            raise ValueError("同一个技能只能提交一组参数")
        fields = {field["key"]: field for field in skill.get("parameters", [])}
        for key, value in form.values.items():
            if key not in fields:
                raise ValueError(f"「{skill['name']}」没有参数 {key}")
            field = fields[key]
            if field.get("options") and value not in field["options"]:
                raise ValueError(f"「{field['label']}」的值不在可选范围内")
        skill["input_values"] = form.values

import pytest

from ruojing.runtime.roles import RoleFileError, load_roles
from ruojing.capabilities import ROLE_IDS
from ruojing.runtime.tools import registry
from ruojing.tools import builtin  # noqa: F401 — registers every tool

ROLE = "---\nid: {id}\nname: 测试\ntools: [read_file]\n{extra}---\n你是测试角色。\n"


def write(tmp_path, name="tester", extra="", role_id=None, text=None):
    (tmp_path / f"{name}.md").write_text(text or ROLE.format(id=role_id or name, extra=extra), "utf-8")


def test_builtin_roles_load_and_only_use_registered_tools():
    roles = load_roles()
    assert set(roles) == ROLE_IDS
    for role in roles.values():
        assert set(role.tools) <= set(registry.names()), role.id
    assert roles["artist"].color == "#ff7eb6"


def test_quotes_bom_crlf_and_colons_in_values(tmp_path):
    text = "\ufeff---\r\nid: tester\r\nname: \"测试: 专家\"\r\ndescription: 一个: 带冒号的描述\r\n" \
           "tools: [read_file, 'list_files']\r\n# 注释行\r\n---\r\n正文\r\n"
    write(tmp_path, text=text)
    role = load_roles(tmp_path)["tester"]
    assert role.name == "测试: 专家"
    assert role.description == "一个: 带冒号的描述"
    assert role.tools == ["read_file", "list_files", "ask_user", "view_image"]


@pytest.mark.parametrize("extra, role_id, message", [
    ("model: gpt\n", None, "未知字段 model"),
    ("tools: [a]\n", None, "字段 tools 重复"),
    ("engines: web\n", None, "engines 应写成"),
    ("", "other", "与文件名不一致"),
    ("", "Bad-Id", "只能包含小写字母"),
])
def test_invalid_role_files_name_the_file_and_problem(tmp_path, extra, role_id, message):
    write(tmp_path, extra=extra, role_id=role_id)
    with pytest.raises(RoleFileError, match=message) as error:
        load_roles(tmp_path)
    assert "tester.md" in str(error.value)


def test_missing_required_field_and_body(tmp_path):
    write(tmp_path, text="---\nid: tester\nname: 测试\n---\n正文\n")
    with pytest.raises(RoleFileError, match="缺少必填字段：tools"):
        load_roles(tmp_path)
    write(tmp_path, text="---\nid: tester\nname: 测试\ntools: [read_file]\n---\n")
    with pytest.raises(RoleFileError, match="缺少角色提示词正文"):
        load_roles(tmp_path)

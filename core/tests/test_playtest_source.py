from ruojing.playtest_source import key_sources


def test_keyboard_failure_locates_registration_definition_and_cross_file_caller(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "input.js").write_text(
        "export function bindInput(move) {\n"
        "  const keys = {\n"
        "    ArrowRight: 'right',\n"
        "    KeyD: 'right',\n"
        "  };\n"
        "  addEventListener('keydown', event => move(keys[event.code]));\n"
        "}\n",
        encoding="utf-8",
    )
    (source / "main.js").write_text(
        "import { bindInput } from './input.js';\n"
        "const move = direction => setPosition(direction);\n"
        "bindInput(move);\n",
        encoding="utf-8",
    )
    origin = "http://127.0.0.1:12345"
    registrations = [{
        "type": "keydown",
        "code": "KeyD",
        "stack": (
            "Error\n"
            f"    at bindInput ({origin}/src/input.js:6:3)\n"
            f"    at {origin}/src/main.js:3:1"
        ),
    }]

    assert key_sources(tmp_path, origin, registrations, {}) == [{
        "event": "keydown",
        "key": "KeyD",
        "registration": {
            "path": "src/input.js", "line": 6, "column": 3, "symbol": "bindInput", "definition_line": 1,
        },
        "callers": [{"path": "src/main.js", "line": 3, "column": 1}],
    }]


def test_keyboard_failure_source_rejects_other_origins_and_non_keyboard_events(tmp_path):
    (tmp_path / "main.js").write_text("addEventListener('keyup', reset);\n", encoding="utf-8")
    registrations = [
        {"type": "keydown", "code": "KeyD", "stack": "at handler (https://example.invalid/main.js:1:1)"},
        {"type": "click", "code": "KeyD", "stack": "at handler (http://127.0.0.1:12345/main.js:1:1)"},
    ]

    assert key_sources(tmp_path, "http://127.0.0.1:12345", registrations, {}) == []

from ruojing.config import Settings
from ruojing.onboarding import OnboardingState


def test_new_workspace_requires_setup_until_completed(tmp_path):
    state = OnboardingState(Settings(tmp_path / "settings.json"))

    assert state.status() == {"required": True, "completed": False}
    assert state.complete() == {"required": False, "completed": True}
    assert state.status() == {"required": False, "completed": True}


def test_existing_workspace_skips_first_run_setup(tmp_path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text("{}", "utf-8")
    state = OnboardingState(Settings(settings_path))

    assert state.status() == {"required": False, "completed": False}


def test_existing_projects_skip_first_run_setup_without_saved_settings(tmp_path):
    project = tmp_path / "projects" / "prj_existing"
    project.mkdir(parents=True)
    (project / "project.json").write_text("{}", "utf-8")
    state = OnboardingState(Settings(tmp_path / "settings.json"))

    assert state.status() == {"required": False, "completed": False}

import importlib.util
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "deploy_realism_release.py"
RETRO_CLOUD_E2E = ROOT / "audit" / "retro_manga_panel_e2e_cloud_w04.json"
SPEC = importlib.util.spec_from_file_location("deploy_realism_release", SCRIPT)


def load_module():
    module = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(module)
    return module


def test_native_release_requires_reviewed_evidence_bytes(tmp_path, monkeypatch):
    module = load_module()
    manifest = tmp_path / 'verification.json'
    monkeypatch.setattr(module, 'DREAMAPI_NATIVE_MANIFEST', manifest)
    assert 'absent' in module.validate_native_dreamapi_evidence()[0]
    manifest.write_text('{"verification":"PASS"}', encoding='utf8')
    assert module.validate_native_dreamapi_evidence() == ['native DreamAPI evidence is absent or not reviewed']
    monkeypatch.setattr(module, 'DREAMAPI_NATIVE_EVIDENCE_SHA256', hashlib.sha256(manifest.read_bytes()).hexdigest())
    errors = module.validate_native_dreamapi_evidence()
    assert 'native DreamAPI request contract invalid' in errors
    assert 'native DreamAPI runtime identity invalid' in errors
    assert 'native DreamAPI submission evidence invalid' in errors
    assert 'native DreamAPI artifact path invalid' in errors


def test_native_evidence_passes_for_the_reviewed_runtime(monkeypatch):
    # The reviewed runtime is a fixed historical commit, not this unreviewed
    # frontend rewrite. Preserve positive evidence coverage without bypassing
    # the production gate for the new shell.
    import subprocess
    from types import SimpleNamespace
    module = load_module()
    baseline = '403503028928f80195a5a3c7cfd3795bccc630a0'
    monkeypatch.setattr(module, 'DREAMAPI_NATIVE_MANIFEST', ROOT / 'audit/dreamapi_direct_final_20260918/verification.json')
    monkeypatch.setattr(module, 'DREAMAPI_NATIVE_EVIDENCE_SHA256', '72880ce8a757800862966df4ea334006596643699c57399cdf7db4842c15a760')
    def check_output(args, **kwargs):
        if args == ['git', 'rev-parse', 'HEAD']:
            return baseline + '\n'
        return subprocess.check_output(args, **kwargs)
    def run(args, **kwargs):
        if args[:4] == ['git', 'diff', '--quiet', 'HEAD']:
            return subprocess.CompletedProcess(args, 0)
        return subprocess.run(args, **kwargs)
    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(**{**vars(subprocess), 'check_output':check_output, 'run':run}))
    assert module.validate_native_dreamapi_evidence() == []


# Refreshed 2026-10-22 by the owner-authorized accretion canary (audit/accretion_canary_20261022).
def test_app_shell_has_reviewed_paid_evidence():
    assert load_module().validate_native_dreamapi_evidence() == []


def test_transparent_host_exception_rejects_unreviewed_digest():
    module = load_module()
    assert not module.reviewed_transparent_host_patch('tested', 'current', '0' * 64)


def test_video_queue_exception_rejects_unreviewed_digest(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', lambda *a, **k: '0'*64)
    assert not module.reviewed_video_queue_patch('41d2e7479bed751c457f7535f1994eae00ebae76', 'current')


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_video_redo_restore_exception_rejects_drift(monkeypatch, changed_payload):
    module = load_module()
    original = module.git_runtime_payload_sha256
    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_video_redo_restore_patch(
        'ec0c01c8668a15337199d489bb01f2328302c6db',
        '15b512482aa25fe43d95d51743715b6427088e05')
    assert not module.reviewed_video_redo_restore_patch(
        'unreviewed-canary', '15b512482aa25fe43d95d51743715b6427088e05')


AV1_VIDEO_REDO_MERGE = '641c08a46232241dd9a7f7cc4d360040cd4593d4'


def test_av1_video_redo_merge_exception_accepts_only_the_reviewed_merge():
    module = load_module()
    tested = module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT
    # 2026-11-11: RELEASE_RELATIVE_PATHS globs static/assets from the working tree. Since the
    # Studio v2 rebuild those hashed names no longer exist in the merge commit, so the old pin
    # can only be re-proven from a checkout whose assets match it.
    frontend = [p for p in module.RELEASE_RELATIVE_PATHS if p.startswith('static/assets/')]
    in_merge = set(subprocess.check_output(
        ['git', 'ls-tree', '-r', '--name-only', AV1_VIDEO_REDO_MERGE, 'static/assets'], cwd=ROOT, text=True).split())
    if set(frontend) <= in_merge:
        assert module.reviewed_av1_video_redo_patch(tested, AV1_VIDEO_REDO_MERGE)
    assert not module.reviewed_av1_video_redo_patch('unreviewed-canary', AV1_VIDEO_REDO_MERGE)
    # Neither branch tip alone carries both server.py changes.
    assert not module.reviewed_av1_video_redo_patch(tested, 'ae6d7968736115bbcda2cc88f5bff596784ee18a')
    assert not module.reviewed_av1_video_redo_patch(tested, 'ca87fa0c44e7259d7976f55c3db4967cb6b75842')


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_av1_video_redo_merge_exception_rejects_drift(monkeypatch, changed_payload):
    module = load_module()
    original = module.git_runtime_payload_sha256
    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_av1_video_redo_patch(
        module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, AV1_VIDEO_REDO_MERGE)


def test_transparent_host_exception_rejects_changed_css(monkeypatch):
    module = load_module()
    import subprocess
    from types import SimpleNamespace
    original = subprocess.check_output
    def altered(args, **kwargs):
        result = original(args, **kwargs)
        if args[:2] == ['git', 'show'] and args[2].startswith(head + ':') and args[2].endswith('.css'):
            result += b'body{display:none}'
        return result
    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(**{**vars(subprocess), 'check_output': altered}))
    record = json.loads(module.DREAMAPI_NATIVE_MANIFEST.read_text(encoding='utf8'))
    head = original(['git', 'rev-parse', 'HEAD'],cwd=ROOT,text=True).strip()
    assert not module.reviewed_transparent_host_patch(record['tested_release_commit'], head,
        '8d08ae62641ac0ee4e7a7612b6c36bce2f9c2871fc0a97ed6799405a9e43b3bb')


def test_app_shell_rejects_frontend_drift(monkeypatch):
    module = load_module()
    original = module.git_runtime_payload_sha256
    tested = json.loads(module.DREAMAPI_NATIVE_MANIFEST.read_bytes())['tested_release_commit']
    calls = []
    def digest(*args, **kwargs):
        if 'static/app.html' in kwargs.get('files', ()) and args[0] != tested:
            calls.append(True)
            if len(calls) > 1:
                return '0' * 64
        return original(*args, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    # Drift that is not visual-only stays rejected.
    monkeypatch.setattr(module, 'visual_only_frontend_change', lambda *args, **kwargs: False)
    assert 'native DreamAPI frontend payload drift' in module.validate_native_dreamapi_evidence()


def test_app_shell_drift_is_accepted_only_through_the_visual_only_rule(monkeypatch):
    module = load_module()
    original = module.git_runtime_payload_sha256
    tested = json.loads(module.DREAMAPI_NATIVE_MANIFEST.read_bytes())['tested_release_commit']
    calls, checked = [], []
    def digest(*args, **kwargs):
        if 'static/app.html' in kwargs.get('files', ()) and args[0] != tested:
            calls.append(True)
            if len(calls) > 1:
                return '0' * 64
        return original(*args, **kwargs)
    def visual(tested, current, show=None):
        checked.append((tested, current))
        return True
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    monkeypatch.setattr(module, 'visual_only_frontend_change', visual)
    assert module.validate_native_dreamapi_evidence() == []
    assert len(checked) == 1 and checked[0][0] != checked[0][1]


def test_public_app_shell_verifies_all_lazy_assets(monkeypatch):
    module = load_module()
    paths = [p for p in module.RELEASE_RELATIVE_PATHS if p.startswith('static/assets/')
             or p in ('static/app.html', 'static/app-manifest.json')]
    payloads = {ROOT / p: (ROOT / p).read_bytes() for p in paths}
    seen = []
    def fetch(base, route, **kwargs):
        seen.append(route)
        path = 'static/app.html' if route in ('/', '/realism', '/video') else route.lstrip('/')
        return payloads[ROOT / path]
    monkeypatch.setattr(module, 'fetch_bytes_resilient', fetch)
    realism, shell, creator = module.verify_public_app_shell('http://example.test', payloads)
    # 4aa41f6: /realism is the queued image-edit page and submits through the shared scheduler.
    assert b'/api/image-edit-generate' in realism
    assert b'genApiBtn' in creator
    assert set(json.loads(payloads[ROOT / 'static/app-manifest.json'])['assets']) <= set(seen)
    monkeypatch.setattr(module, 'fetch_bytes_resilient', lambda *a, **k: b'wrong')
    with pytest.raises(RuntimeError, match='app shell mismatch'):
        module.verify_public_app_shell('http://example.test', payloads)


def test_singularity_exception_rejects_scene_asset_drift(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', lambda *args, **kwargs: '0' * 64)
    assert not module.reviewed_singularity_patch('tested', 'current', module.REVIEWED_SINGULARITY_RUNTIME_SHA256)
    assert not module.reviewed_singularity_patch('tested', 'current', '0' * 64)


def test_singularity_release_packages_local_scene_and_licence():
    module = load_module()
    required = {'static/singularity/workbench.js','static/singularity/theme.css',
                'static/singularity/shaders.js','static/singularity/vendor/LICENSE',
                'static/singularity/vendor/build/three.core.js',
                'static/singularity/vendor/build/three.module.js'}
    assert required <= set(module.RELEASE_RELATIVE_PATHS)


def test_native_evidence_rejects_runtime_drift(monkeypatch):
    module = load_module()
    original = module.git_runtime_payload_sha256
    calls = []
    def digest(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs) if len(calls) == 1 else '0' * 64
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert 'native DreamAPI runtime payload drift' in module.validate_native_dreamapi_evidence()


def test_error_presentation_exception_rejects_other_code_changes():
    module = load_module()
    before = 'def public_job_error(job):\n    return "old"\n\ndef submit():\n    return 1\n'
    after = before.replace('"old"', '"中文"')
    assert module.only_public_error_changed(before, after)
    assert not module.only_public_error_changed(before, after.replace('return 1', 'return 2'))
    assert not module.only_public_error_changed(before, after + '\nimport os\n')
    assert not module.only_public_error_changed(before, after.replace('def public_job_error', '@side_effect\ndef public_job_error'))


def test_admission_exception_cannot_change_generation_or_routes():
    module = load_module()
    before = 'BILLABLE_GLOBAL_HOURLY_LIMIT = 10\ndef billable_quota_status():\n    return True\ndef dreamapi_run_image():\n    return 1\nclass Handler:\n    def _billable_quota_rejection(self):\n        return True\n    def do_POST(self):\n        return 1\n'
    after = before.replace('BILLABLE_GLOBAL_HOURLY_LIMIT = 10\n','').replace('return True','return False')
    assert module.only_error_and_admission_changed(before, after)
    assert not module.only_error_and_admission_changed(before, after.replace('return 1','return 2',1))
    assert not module.only_error_and_admission_changed(before, after.replace('def do_POST(self):\n        return 1','def do_POST(self):\n        return 2'))
    assert not module.only_error_and_admission_changed(before, after.replace('def billable_quota_status', '@execute\ndef billable_quota_status'))


def complete_workflow(internal_id, name, workflow_id):
    return {
        "id": internal_id,
        "name": name,
        "kind": "rh_workflow",
        "backend": "runninghub",
        "rh_workflow_id": workflow_id,
        "rh_schema_complete": True,
        "source_api_json_sha256": "a" * 64,
        "rh_media": {
            "source_image": {
                "node": "101",
                "field": "image",
                "type": "image",
                "required": True,
            }
        },
        "rh_params": {
            "enabled": {
                "node": "102",
                "field": "enabled",
                "type": "boolean",
                "default": False,
            }
        },
    }


def complete_config(module):
    return {
        "workflows": [
            complete_workflow(internal_id, name, str(2100000000000000000 + index))
            for index, (internal_id, name) in enumerate(module.TARGET_WORKFLOWS.items(), 1)
        ]
    }


def test_release_manifest_is_complete_and_excludes_nonproduction_files():
    module = load_module()
    expected = {
        "server.py",
        "config.json",
        "static/index.html",
        "static/promptgen.html",
        "static/original_sketch.html",
        "static/original_graphic.html",
        "static/realcomic.html",
        "static/realism.html",
        "static/video.html",
        "static/previews/manifest.json",
        "static/previews/realism-realcomic.webp",
        "static/previews/realism-krea2.webp",
        "static/previews/realism-2511.webp",
        "static/previews/realism-multisample.webp",
        "static/previews/realism-qwen-zi.webp",
        "static/previews/realism-zi-flowmatch.webp",
        "static/previews/realism-anime-stocking.webp",
        "static/previews/style-cold.webp",
        "static/previews/style-sketch.webp",
        "static/previews/style-original-sketch.webp",
        "static/previews/style-graphic.webp",
        "static/previews/style-original-graphic.webp",
        "static/previews/style-hanmanga.webp",
        "static/previews/style-nff.webp",
        "static/previews/realism-realcomic.thumb.webp",
        "static/previews/realism-krea2.thumb.webp",
        "static/previews/realism-2511.thumb.webp",
        "static/previews/realism-multisample.thumb.webp",
        "static/previews/realism-qwen-zi.thumb.webp",
        "static/previews/realism-zi-flowmatch.thumb.webp",
        "static/previews/realism-anime-stocking.thumb.webp",
        "static/previews/style-cold.thumb.webp",
        "static/previews/style-sketch.thumb.webp",
        "static/previews/style-original-sketch.thumb.webp",
        "static/previews/style-graphic.thumb.webp",
        "static/previews/style-original-graphic.thumb.webp",
        "static/previews/style-hanmanga.thumb.webp",
        "static/previews/style-nff.thumb.webp",
        "static/previews/style-retro-manga-luxury.webp",
        "static/previews/style-retro-manga-luxury.thumb.webp",
        "tools/panel_liveness_watchdog.py",
        "deploy/comfy-panel-watchdog.service",
        # 547e6cc: H3 edit graph read by server.py at runtime.
        "video_wf/h3_edit_multi_api.json",
        "deploy/comfy-panel-watchdog.timer",
    }
    # server.py and every local module it imports, derived independently of the release tool.
    expected.update(local_import_closure("server.py"))
    style_data = ["static/" + path.name for path in (ROOT / "static").glob("style-configs.*.json")]
    assert len(style_data) == 1
    expected.update(style_data)
    expected.update({'static/app.html','static/app-manifest.json'})
    expected.update(path.lstrip('/') for path in json.loads((ROOT/'static/app-manifest.json').read_text(encoding='utf8'))['assets'])
    expected.update(path.relative_to(ROOT).as_posix()
                    for path in (ROOT / 'static/singularity').rglob('*') if path.is_file())
    assert set(module.RELEASE_RELATIVE_PATHS) == expected
    assert not any(path.startswith(("tests/", "audit/")) for path in module.RELEASE_RELATIVE_PATHS)


def local_import_closure(entry, root=ROOT):
    """Independent reference for the release tool: every root-level .py reachable from entry."""
    import ast
    found, pending = set(), [entry]
    while pending:
        relative = pending.pop()
        if relative in found:
            continue
        found.add(relative)
        for node in ast.walk(ast.parse((root / relative).read_text(encoding="utf-8"))):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            pending.extend(name.split(".")[0] + ".py" for name in names
                           if (root / (name.split(".")[0] + ".py")).is_file())
    return found


def test_release_manifest_ships_every_local_module_server_imports():
    # Previously a hand-written list that missed membership_* and result_image_cache, so a formal
    # release would have staged a server.py whose sibling modules were not updated.
    module = load_module()
    local = local_import_closure("server.py")
    assert {"membership_http.py", "membership_auth.py", "membership_store.py",
            "membership_media.py", "result_image_cache.py"} <= local
    assert set(module.SERVER_RUNTIME_MODULE_PATHS) == local
    assert local <= set(module.RELEASE_RELATIVE_PATHS), sorted(local - set(module.RELEASE_RELATIVE_PATHS))


def test_server_runtime_modules_follow_lazy_and_transitive_imports(tmp_path):
    module = load_module()
    (tmp_path / "server.py").write_text(
        "import json, first\nfrom second import thing\ndef late():\n    import lazy\n", encoding="utf-8")
    (tmp_path / "first.py").write_text("import nested.sub\n", encoding="utf-8")
    (tmp_path / "nested.py").write_text("", encoding="utf-8")
    (tmp_path / "second.py").write_text("import first\n", encoding="utf-8")
    (tmp_path / "lazy.py").write_text("", encoding="utf-8")
    (tmp_path / "unused.py").write_text("", encoding="utf-8")
    assert module.server_runtime_module_paths(tmp_path) == (
        "first.py", "lazy.py", "nested.py", "second.py", "server.py")

    (tmp_path / "lazy.py").write_text("from . import sibling\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="relative import"):
        module.server_runtime_module_paths(tmp_path)
    (tmp_path / "lazy.py").write_text("import pkg\n", encoding="utf-8")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="local package"):
        module.server_runtime_module_paths(tmp_path)


def test_release_creates_every_remote_parent_directory():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "remote_parent_paths" in source
    assert "mkdir -p" in source
    assert "pathlib.PurePosixPath(remote).parent" in source


def test_staging_upload_verifies_each_file_and_rotates_only_before_backup():
    source = SCRIPT.read_text(encoding="utf-8")
    stage = source.split("def stage_file_resilient", 1)[1].split("def backup_release", 1)[0]
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert "for attempt in range(1, 4)" in stage
    assert "client.open_sftp()" not in stage
    assert "staging mismatch" in stage
    assert deploy.count("client.open_sftp()") == 1
    assert "stage_file_resilient(client, sftp," in deploy
    assert deploy.index("sftp = client.open_sftp()") < deploy.index(
        "for local, remote in files.items():"
    )
    assert deploy.index("staged_files += 1") < deploy.index('print(f"STAGING_CONNECTION_ROTATED')
    assert deploy.index('print(f"STAGING_CONNECTION_ROTATED') < deploy.index("backup_release(")
    assert "replace_staging_connection" not in deploy.split("backup_release(", 1)[1]


def test_watchdog_units_are_installed_and_verified():
    source = SCRIPT.read_text(encoding="utf-8")
    service = (ROOT / "deploy" / "comfy-panel-watchdog.service").read_text(encoding="utf-8")
    assert "install_watchdog_units" in source
    assert "systemctl daemon-reload" in source
    assert "enable --now comfy-panel-watchdog.timer" in source
    assert "is-enabled comfy-panel-watchdog.timer" in source
    assert "is-active comfy-panel-watchdog.timer" in source
    assert "systemctl unmask --runtime comfy-panel-watchdog.service" in source
    assert "sudo systemctl start comfy-panel-watchdog.service" in source
    assert "watchdog service execution verification failed" in source
    assert "verify_installed_watchdog_contract(client)" in source
    verifier = source.split("def verify_installed_watchdog_contract", 1)[1].split(
        "def install_watchdog_units", 1
    )[0]
    assert "FragmentPath" in verifier and "DropInPaths" in verifier
    assert "watchdog effective ExecStart mismatch" in verifier
    assert "watchdog effective timer schedule mismatch" in verifier
    assert "TimersMonotonic" in verifier and "Persistent" in verifier
    assert "OnBootUSec=2min" in verifier
    assert "OnUnitActiveUSec=1min" in verifier
    assert "OnBootSec=2min" not in verifier
    assert "OnUnitActiveSec=1min" not in verifier
    assert "capture_watchdog_state" in source
    assert "restore_watchdog_state" in source
    assert "ExecStart=/usr/bin/python3 /usr/local/libexec/comfy-panel-watchdog.py" in service
    assert "/home/admin/comfy-panel/tools/panel_liveness_watchdog.py" not in service
    assert "sudo install -o root -g root -m 0755" in source
    assert "/usr/local/libexec/comfy-panel-watchdog.py" in source


def test_watchdog_rollback_restores_exact_unit_contents_and_states(monkeypatch):
    module = load_module()
    import base64
    old_service = b"[Service]\nExecStart=/old/panel-watchdog\n"
    captured = {
        "service_exists": True,
        "service_b64": base64.b64encode(old_service).decode(),
        "service_mode": 0o640,
        "timer_exists": False,
        "timer_b64": "",
        "timer_mode": None,
        "service_active": "inactive",
        "service_enabled": "disabled",
        "timer_enabled": "enabled",
        "timer_active": "active",
        "executable_exists": True,
        "executable_b64": base64.b64encode(b"#!/usr/bin/python3\n# old\n").decode(),
        "executable_mode": 0o755,
    }
    calls = []
    def fake_command(client, text, timeout=240):
        calls.append(text)
        return json.dumps(captured) if "print(json.dumps" in text else ""
    monkeypatch.setattr(module, "command", fake_command)
    state = module.capture_watchdog_state(object())
    module.restore_watchdog_state(object(), state)
    assert state == captured
    assert any(captured["service_b64"] in command for command in calls)
    assert any("rm -f /etc/systemd/system/comfy-panel-watchdog.timer" in command for command in calls)
    assert any("systemctl enable comfy-panel-watchdog.timer" in command for command in calls)
    assert any("systemctl start comfy-panel-watchdog.timer" in command for command in calls)
    assert any(captured["executable_b64"] in command for command in calls)


def test_release_gate_runs_script_contracts_and_pytest_files(tmp_path, monkeypatch):
    module = load_module()
    script_test = tmp_path / "test_script_contract.py"
    pytest_test = tmp_path / "test_runtime.py"
    script_test.write_text("raise SystemExit(0)\n", encoding="utf-8")
    pytest_test.write_text("def test_runtime():\n    assert True\n", encoding="utf-8")
    scripts, pytest_files = module.classify_release_tests(tmp_path)
    assert scripts == [script_test]
    assert pytest_files == [pytest_test]

    calls = []
    class Result:
        returncode = 0
        stdout = ""
    def fake_run(command, **kwargs):
        calls.append(command)
        return Result()
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    module.run_release_tests(tmp_path)
    assert [module.sys.executable, str(script_test)] in calls
    assert any(call[:4] == [module.sys.executable, "-m", "pytest", "-q"] and str(pytest_test) in call for call in calls)


def test_release_gate_has_no_known_red_test_exceptions():
    module = load_module()
    assert module.KNOWN_BASELINE_SCRIPT_FAILURES == {}


def test_current_config_passes_without_credentials_or_ssh_needed():
    module = load_module()
    current = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    result = module.validate_release_config(current)
    assert result["ready"] is True
    assert result["missing_targets"] == []
    assert result["invalid_targets"] == []


def test_complete_real_workflows_pass_config_validation():
    module = load_module()
    result = module.validate_release_config(complete_config(module))
    assert result == {"ready": True, "missing_targets": [], "invalid_targets": []}


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("rh_workflow_id", "fixture-never-sent", "provider id"),
        ("rh_workflow_id", "123", "provider id"),
        ("rh_schema_complete", False, "schema"),
        ("source_api_json_sha256", "not-a-hash", "source hash"),
        ("rh_media", {}, "media"),
        ("rh_params", {}, "params"),
    ],
)
def test_incomplete_or_placeholder_workflows_block_release(field, value, reason):
    module = load_module()
    config = complete_config(module)
    config["workflows"][0][field] = value
    result = module.validate_release_config(config)
    assert result["ready"] is False
    assert result["missing_targets"] == []
    assert any(reason in item["reasons"] for item in result["invalid_targets"])


def test_unauthenticated_server_requires_separate_explicit_acceptance():
    module = load_module()
    source = "class Handler:\n    def _auth(self):\n        return True\n"
    assert module.auth_is_disabled(source) is True
    decision = module.preflight_decision(
        complete_config(module),
        source,
        execute=True,
        allow_unauthenticated_public=False,
    )
    assert decision["ready"] is False
    assert "unauthenticated public access not accepted" in decision["blockers"]


def test_dry_run_never_allows_remote_mutation_even_when_config_is_complete():
    module = load_module()
    authenticated = "class Handler:\n    def _auth(self):\n        return self.headers.get('X') == 'Y'\n"
    decision = module.preflight_decision(
        complete_config(module),
        authenticated,
        execute=False,
        allow_unauthenticated_public=False,
    )
    assert decision["config_ready"] is True
    assert decision["ready"] is False
    assert "--execute not supplied" in decision["blockers"]


def test_release_targets_match_all_six_active_private_workflows():
    module = load_module()
    expected = {
        "realism_krea2", "realism_2511", "realism_multisample", "realism_qwen_zi",
        "realism_4k_text", "realism_zi_flowmatch",
    }
    assert set(module.TARGET_WORKFLOW_IDS) == expected
    current = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    result = module.validate_release_config(current)
    assert result["ready"] is True
    assert result["missing_targets"] == []
    assert result["invalid_targets"] == []


def test_atomic_release_contract_contains_stage_backup_verify_and_rollback():
    text = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
    required = [
        "new_release_transaction",
        "acquire_release_lock",
        "release_release_lock",
        "backup_release",
        "rollback_release",
        "staging mismatch",
        "live mismatch",
        "posix_rename",
        "systemctl stop comfy-panel",
        "systemctl start comfy-panel",
        "/api/health",
        "/realism",
        "/api/workflows",
        "PUBLIC_MARKERS_OK",
    ]
    assert all(token in text for token in required)
    assert all(marker in text for marker in ["fixture_3in1", "fixture-never-sent", "realism_fixture"])
    module = load_module()
    assert not any(path.startswith(("tests/", "audit/")) for path in module.RELEASE_RELATIVE_PATHS)
    assert "RUNNINGHUB_API_KEY=" not in text


def test_release_uses_exclusive_remote_lock_and_unique_transaction_paths():
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'RELEASE_LOCK_DIR = REMOTE_ROOT + "/.release.lock"' in source
    assert 'RELEASE_TRANSACTIONS_DIR = REMOTE_ROOT + "/.release-transactions"' in source
    assert "uuid.uuid4().hex" in source
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args", 1)[0]
    assert "transaction = new_release_transaction()" in deploy_body
    assert "acquire_release_lock(client, transaction)" in deploy_body
    assert "release_release_lock(client, transaction)" in deploy_body
    assert "transaction_file(transaction" in deploy_body
    assert deploy_body.index("acquire_release_lock") < deploy_body.index("stage_file_resilient")
    assert deploy_body.rindex("release_release_lock") > deploy_body.index("rollback_release")


def test_backup_manifest_is_atomically_written_and_hash_verified_before_restore():
    source = SCRIPT.read_text(encoding="utf-8")
    backup = source.split("def backup_release(", 1)[1].split("def rollback_release", 1)[0]
    rollback = source.split("def rollback_release(", 1)[1].split("def fetch_json", 1)[0]
    assert "manifest_tmp" in backup and "replace(" in backup
    assert "manifest_sha256" in backup
    assert "hashlib.sha256" in backup
    assert "hmac.compare_digest" in rollback
    assert rollback.index("hmac.compare_digest") < rollback.index("for remote in remote_paths")


def test_release_pins_the_ssh_host_key_for_public_key_authentication():
    module = load_module()
    source = SCRIPT.read_text(encoding="utf-8")
    assert "AutoAddPolicy" not in source
    assert "PinnedSHA256Policy" in source
    assert "hmac.compare_digest" in source
    assert "paramiko.Ed25519Key.from_private_key_file" in source
    assert "pkey=deploy_key" in source
    assert "password=" not in source
    assert module.SSH_HOST_KEY_SHA256.startswith("SHA256:")
    assert len(module.SSH_HOST_KEY_SHA256) == 50


def test_release_stops_the_service_for_the_complete_file_set_switch():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args", 1)[0]
    stop_at = deploy_body.index('command(client, "sudo systemctl stop comfy-panel"')
    switch_at = deploy_body.index("for remote in remote_paths:", stop_at)
    verify_at = deploy_body.index("live mismatch", switch_at)
    start_at = deploy_body.index('command(client, "sudo systemctl start comfy-panel"', verify_at)
    assert stop_at < switch_at < verify_at < start_at

    rollback_body = source.split("def rollback_release(", 1)[1].split("def fetch_json", 1)[0]
    rollback_stop = rollback_body.index('command(client, "sudo systemctl stop comfy-panel"')
    restore_at = rollback_body.index("for remote in remote_paths:")
    rollback_start = rollback_body.index(
        'command(client, "sudo systemctl start comfy-panel"', restore_at
    )
    assert rollback_stop < restore_at < rollback_start


def app_shell_release_payloads(module):
    paths = [p for p in module.RELEASE_RELATIVE_PATHS if p.startswith('static/assets/')
             or p in ('static/app.html', 'static/app-manifest.json',
                      'static/previews/style-retro-manga-luxury.webp')]
    return {ROOT / p: (ROOT / p).read_bytes() for p in paths}


def serve_payloads(payloads, calls):
    def fetch(base, route, **kwargs):
        calls.append((route, kwargs))
        entry = route.split('?', 1)[0] in ('/', '/realism', '/video')
        return payloads[ROOT / ('static/app.html' if entry else route.lstrip('/'))]
    return fetch


def test_release_checks_the_creator_through_public_app_shell_assets_only():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args", 1)[0]
    assert "verify_public_app_shell_release(public_base, payloads)" in deploy_body
    # The login gate hides these since the membership cutover.
    for hidden in ('"/api/health"', '"/api/workflows"', "/static/previews/", "/static/style-configs"):
        assert hidden not in deploy_body
    assert not hasattr(load_module(), "verify_public_creator_config")


def test_public_app_shell_release_checks_creator_styles_through_hashed_assets(monkeypatch):
    module = load_module()
    payloads = app_shell_release_payloads(module)
    calls = []
    monkeypatch.setattr(module, 'fetch_bytes_resilient', serve_payloads(payloads, calls))
    realism, shell, creator = module.verify_public_app_shell_release('https://origin.test', payloads)
    assert shell == payloads[ROOT / 'static/app.html']
    assert b'/api/image-edit-generate' in realism and b'genApiBtn' in creator
    manifest = json.loads(payloads[ROOT / 'static/app-manifest.json'])
    routes = [route for route, _ in calls]
    assert set(manifest['assets']) <= set(routes)
    assert ('/?style=retro_manga_luxury', True) in {
        (route, kwargs.get('accept_gzip', False)) for route, kwargs in calls}
    # Every public response shares one absolute deadline.
    deadlines = {kwargs.get('deadline') for _, kwargs in calls}
    assert len(deadlines) == 1 and None not in deadlines
    assert not [route for route in routes
                if route.startswith(('/static/previews/', '/static/style-configs.', '/api/'))]


def test_public_app_shell_release_rejects_style_preview_and_route_drift(monkeypatch):
    module = load_module()
    payloads = app_shell_release_payloads(module)
    manifest = json.loads(payloads[ROOT / 'static/app-manifest.json'])
    creator_module = payloads[ROOT / manifest['pages']['/']['module'].lstrip('/')]
    routes = json.loads(re.search(rb'const STYLE_ASSETS=(\{[^;]*\});', creator_module).group(1))
    retro = ROOT / routes['retro_manga_luxury'].lstrip('/')
    preview = ROOT / 'static/previews/style-retro-manga-luxury.webp'

    def check(mutated, message, fetch=None):
        monkeypatch.setattr(module, 'fetch_bytes_resilient', fetch or serve_payloads(mutated, []))
        with pytest.raises(RuntimeError, match=message):
            module.verify_public_app_shell_release('https://origin.test', mutated)

    profile = json.loads(payloads[retro])
    check({**payloads, retro: json.dumps(dict(profile, trigger='other')).encode()},
          'style config mismatch: retro_manga_luxury')
    check({**payloads, preview: b'other'}, 'preview mismatch')
    check({key: value for key, value in payloads.items() if key != preview}, 'preview mismatch')
    served = serve_payloads(payloads, [])
    check(payloads, 'style route mismatch', fetch=lambda base, route, **kwargs:
          b'wrong' if route.startswith('/?') else served(base, route, **kwargs))
    check({key: value for key, value in payloads.items() if key != ROOT / 'static/app.html'},
          'missing the App Shell')


def test_resilient_fetch_retries_within_a_single_wall_clock_budget(monkeypatch):
    module = load_module()
    calls = []
    ticks = iter([0.0, 0.0, 0.0, 2.0, 2.0, 2.0])
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks, 2.0))
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)

    def flaky(base, path, timeout=60, accept_gzip=False):
        calls.append(timeout)
        if len(calls) < 3:
            raise TimeoutError("transient")
        return b"ok"

    monkeypatch.setattr(module, "fetch_bytes", flaky)
    assert module.fetch_bytes_resilient(
        "http://test", "/large", timeout=20, attempts=3, deadline=30.0
    ) == b"ok"
    assert len(calls) == 3
    assert all(0 < value <= 20 for value in calls)


def test_resilient_fetch_stops_when_wall_clock_budget_is_exhausted(monkeypatch):
    module = load_module()
    ticks = iter([0.0, 31.0])
    monkeypatch.setattr(module.time, "monotonic", lambda: next(ticks, 31.0))
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        module, "fetch_bytes",
        lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("transient")),
    )
    with pytest.raises(RuntimeError, match="public large response verification timeout"):
        module.fetch_bytes_resilient(
            "http://test", "/large", timeout=20, attempts=3, deadline=30.0
        )


def test_release_liveness_does_not_depend_on_local_comfy_tunnel():
    module = load_module()
    assert hasattr(module, "wait_for_live")
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args", 1)[0]
    rollback_body = source.split("def rollback_release(", 1)[1].split("def fetch_json", 1)[0]
    assert "wait_for_live(public_base" in deploy_body
    assert "wait_for_live(public_base" in rollback_body
    assert 'not health.get("local_comfy_ok")' not in deploy_body


def test_rollback_liveness_accepts_the_previous_release_without_api_live(monkeypatch):
    module = load_module()
    calls = []
    def fake_fetch(base, path):
        calls.append(path)
        if path == "/api/live":
            raise module.urllib.request.HTTPError(base + path, 404, "missing", {}, None)
        if path == "/api/workflows":
            return [{"id": "anima02"}]
        raise AssertionError(path)
    monkeypatch.setattr(module, "fetch_json", fake_fetch)
    assert module.wait_for_live("http://old", timeout=0.1, allow_legacy=True) == {
        "ok": True, "service": "comfy-panel-legacy"
    }
    assert calls == ["/api/live", "/api/workflows"]


def test_release_rollback_uses_manifest_retry_and_post_restore_verification():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "transaction['manifest']" in text
    assert "transaction['manifest_sha256']" in text
    assert 'stat.st_size == 0' not in text
    assert "wait_for_live" in text
    assert "rollback verification mismatch" in text
    assert "rollback health failed" in text


def test_rollback_keeps_panel_stopped_when_a_file_restore_fails(monkeypatch):
    module = load_module()
    remote_paths = [module.REMOTE_ROOT + "/a", module.REMOTE_ROOT + "/b"]
    manifest = {
        remote_paths[0]: {"exists": True, "sha256": "a" * 64, "mode": 0o640},
        remote_paths[1]: {"exists": True, "sha256": "b" * 64, "mode": 0o600},
    }
    manifest_raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    manifest_digest = module.hashlib.sha256(manifest_raw.encode("utf-8")).hexdigest()
    calls = []

    def fake_command(client, text, timeout=240):
        calls.append(text)
        if "/tx/manifest.sha256" in text:
            return manifest_digest + "\n"
        if "/tx/manifest.json" in text:
            return manifest_raw
        if text.startswith("cp --") and remote_paths[1] in text:
            raise RuntimeError("restore b failed")
        if "hashlib.sha256" in text and (remote_paths[0] in text or "/tx/backup/a" in text):
            return "a" * 64 + "\n"
        if "hashlib.sha256" in text and (remote_paths[1] in text or "/tx/backup/b" in text):
            return "b" * 64 + "\n"
        return ""

    monkeypatch.setattr(module, "command", fake_command)
    monkeypatch.setattr(module, "wait_for_live", lambda *args, **kwargs: {"ok": True})
    transaction = {
        "manifest": "/tx/manifest.json", "manifest_sha256": "/tx/manifest.sha256",
        "backup_root": "/tx/backup",
    }
    with pytest.raises(RuntimeError, match="restore b failed"):
        module.rollback_release(object(), object(), remote_paths, transaction, public_base="http://test")
    assert any("systemctl stop comfy-panel" in text for text in calls)
    assert not any("systemctl start comfy-panel" in text for text in calls)


def test_rollback_keeps_panel_stopped_when_backup_manifest_is_unreadable(monkeypatch):
    module = load_module()
    calls = []

    def fake_command(client, text, timeout=240):
        calls.append(text)
        if "/tx/manifest.json" in text:
            return "not-json"
        return ""

    monkeypatch.setattr(module, "command", fake_command)
    monkeypatch.setattr(module, "wait_for_live", lambda *args, **kwargs: {"ok": True})
    transaction = {"manifest": "/tx/manifest.json", "manifest_sha256": "/tx/manifest.sha256"}
    with pytest.raises(RuntimeError, match="backup manifest"):
        module.rollback_release(object(), object(), ["/remote/a"], transaction, public_base="http://test")
    assert any("systemctl stop comfy-panel" in text for text in calls)
    assert not any("systemctl start comfy-panel" in text for text in calls)


def test_rollback_keeps_panel_stopped_when_liveness_check_raises(monkeypatch):
    module = load_module()
    remote = module.REMOTE_ROOT + "/a"
    manifest = {remote: {"exists": True, "sha256": "a" * 64, "mode": 0o640}}
    manifest_raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    manifest_digest = module.hashlib.sha256(manifest_raw.encode("utf-8")).hexdigest()
    calls = []

    def fake_command(client, text, timeout=240):
        calls.append(text)
        if "/tx/manifest.sha256" in text:
            return manifest_digest + "\n"
        if "/tx/manifest.json" in text:
            return manifest_raw
        if "hashlib.sha256" in text:
            return "a" * 64 + "\n"
        return ""

    monkeypatch.setattr(module, "command", fake_command)
    monkeypatch.setattr(module, "wait_for_live", lambda *args, **kwargs: (_ for _ in ()).throw(
        RuntimeError("liveness timeout: connection refused")))
    transaction = {
        "manifest": "/tx/manifest.json", "manifest_sha256": "/tx/manifest.sha256",
        "backup_root": "/tx/backup",
    }
    with pytest.raises(RuntimeError, match="rollback health"):
        module.rollback_release(object(), object(), [remote], transaction,
                                public_base="http://test")
    start_index = max(i for i, text in enumerate(calls)
                      if "systemctl start comfy-panel" in text)
    assert any(i > start_index and "systemctl stop comfy-panel" in text
               for i, text in enumerate(calls))


def test_deploy_stops_and_masks_watchdog_service_and_timer_before_swap():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    isolation_at = deploy_body.index("isolate_watchdog(client)")
    stop_at = deploy_body.index('command(client, "sudo systemctl stop comfy-panel"')
    swap_at = deploy_body.index("for remote in remote_paths:", stop_at)
    assert isolation_at < stop_at < swap_at


def test_watchdog_isolation_fails_closed_and_verifies_systemd_state(monkeypatch):
    module = load_module()
    calls = []
    def fake_command(client, text, timeout=240):
        calls.append(text)
        if text.startswith("python3 -c"):
            return "inactive\ndisabled\ninactive\nmasked-runtime\n"
        return ""

    monkeypatch.setattr(module, "command", fake_command)
    module.isolate_watchdog(object())
    assert "systemctl disable --runtime --now comfy-panel-watchdog.timer" in calls[0]
    assert "systemctl disable --now comfy-panel-watchdog.timer" in calls[0]
    assert "systemctl disable --runtime --now comfy-panel-watchdog.service" in calls[1]
    assert "systemctl stop comfy-panel-watchdog.service" in calls[1]
    assert "systemctl mask --runtime comfy-panel-watchdog.service" in calls[2]
    assert all("LoadState" in command and "not-found" in command for command in calls[:3])
    assert all("|| true" not in command for command in calls[:3])
    assert len(calls) == 5
    assert calls[3].startswith("sudo python3 -c")
    assert calls[4].startswith("python3 -c")


def test_watchdog_snapshot_rejects_custom_systemd_link_topology_before_mutation():
    source = SCRIPT.read_text(encoding="utf-8")
    capture = source.split("def capture_watchdog_state", 1)[1].split(
        "def validate_watchdog_state", 1
    )[0]
    assert "os.walk(root,followlinks=False)" in capture
    assert "related_links()" in capture
    assert "unsupported watchdog FragmentPath/DropInPaths" in capture
    assert "unsupported watchdog install topology" in capture
    assert "custom watchdog systemd link topology cannot be restored exactly" in capture
    assert "custom watchdog service enablement cannot be restored exactly" in capture


def test_watchdog_isolation_rejects_any_non_isolated_state(monkeypatch):
    module = load_module()
    for replies in (["active", "disabled", "inactive", "masked"],
                    ["inactive", "enabled", "inactive", "masked"],
                    ["inactive", "disabled", "active", "masked"],
                    ["inactive", "disabled", "inactive", "disabled"]):
        payload = "\n".join(replies) + "\n"
        monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                            payload if text.startswith("python3 -c") else "")
        with pytest.raises(RuntimeError, match="watchdog isolation failed"):
            module.isolate_watchdog(object())


def test_watchdog_restore_preserves_runtime_timer_mask(monkeypatch):
    module = load_module()
    state = {
        "service_exists": False, "service_b64": "", "service_mode": None,
        "timer_exists": False, "timer_b64": "", "timer_mode": None,
        "executable_exists": False, "executable_b64": "", "executable_mode": None,
        "service_active": "inactive", "service_enabled": "disabled",
        "timer_active": "inactive", "timer_enabled": "masked-runtime",
    }
    calls = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        calls.append(text) or (json.dumps(state) if "print(json.dumps" in text else ""))
    module.restore_watchdog_state(object(), state)
    assert any("mask --runtime comfy-panel-watchdog.timer" in text for text in calls)


def test_watchdog_state_probe_accepts_expected_nonzero_systemctl_status(monkeypatch):
    module = load_module()
    calls = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        calls.append(text) or "inactive\ndisabled\ninactive\nmasked\n")
    assert module.watchdog_isolation_state(object()) == ("inactive", "disabled", "inactive", "masked")
    assert len(calls) == 1
    assert "subprocess.run" in calls[0]


def test_watchdog_isolation_accepts_inactive_static_service_with_disabled_timer(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        "inactive\ndisabled\ninactive\nstatic\n" if text.startswith("python3 -c") else "")
    module.isolate_watchdog(object())


def test_pre_swap_watchdog_isolation_is_premarked_and_restored_by_deploy():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    mark = deploy.index("watchdog_isolated = True")
    isolate = deploy.index("isolate_watchdog(client)", mark)
    handler = deploy.index("except BaseException as preparation_error:", isolate)
    restore = deploy.index("restore_watchdog_state(client, watchdog_state)", handler)
    assert mark < isolate < handler < restore


def test_watchdog_snapshot_restores_service_mask_state(monkeypatch):
    module = load_module()
    import base64
    captured = {
        "service_exists": True, "service_b64": base64.b64encode(b"service").decode(), "service_mode": 0o644,
        "timer_exists": True, "timer_b64": base64.b64encode(b"timer").decode(), "timer_mode": 0o644,
        "executable_exists": True, "executable_b64": base64.b64encode(b"script").decode(), "executable_mode": 0o755,
        "service_active": "inactive", "service_enabled": "masked-runtime",
        "timer_active": "inactive", "timer_enabled": "masked",
    }
    calls = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        calls.append(text) or (json.dumps(captured) if "print(json.dumps" in text else ""))
    state = module.capture_watchdog_state(object())
    module.restore_watchdog_state(object(), state)
    assert state["service_enabled"] == "masked-runtime"
    assert any("mask --runtime comfy-panel-watchdog.service" in text for text in calls)
    assert any("mask comfy-panel-watchdog.timer" in text for text in calls)


def test_deploy_keeps_lock_after_uncertain_rollback():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert "rollback_uncertain" in deploy_body
    assert 'if lock_acquired and not rollback_uncertain:' in deploy_body


def test_secondary_watchdog_isolation_is_inside_uncertain_rollback_guard():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    handler = deploy_body.split('print("PUBLIC_MARKERS_OK")', 1)[1].split("finally:", 1)[0]
    assert handler.index("try:") < handler.index("isolate_watchdog(client)")
    assert "rollback_uncertain = True" in handler
    assert 'write_transaction_phase(client, transaction, "rollback-failed")' in handler


def test_watchdog_restore_failure_keeps_release_lock_and_marks_rollback_failed():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    restore_tail = deploy_body.split("restore_watchdog_state(client, watchdog_state)", 1)[1]
    failure_block = restore_tail.split("raise\n            raise", 1)[0]
    assert "except BaseException:" in failure_block
    assert "rollback_uncertain = True" in failure_block
    assert 'write_transaction_phase(client, transaction, "rollback-failed")' in failure_block


def test_release_transaction_permissions_metadata_and_cleanup_are_hardened():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "chmod 0700" in source
    assert "chmod 0600" in source
    assert '"mode"' in source
    assert "chmod" in source.split("def rollback_release", 1)[1].split("def fetch_json", 1)[0]
    assert "cleanup_release_transaction" in source
    assert "transaction retention" in source
    acquire = source.split("def acquire_release_lock", 1)[1].split("def release_release_lock", 1)[0]
    assert "trap" in acquire and "RELEASE_LOCK_DIR" in acquire


def test_watchdog_snapshot_and_restore_include_oneshot_service_state():
    source = SCRIPT.read_text(encoding="utf-8")
    capture = source.split("def capture_watchdog_state", 1)[1].split("def restore_watchdog_state", 1)[0]
    restore = source.split("def restore_watchdog_state", 1)[1].split("def remove_watchdog_units", 1)[0]
    assert "service_active" in capture
    assert "service_active" in restore
    assert "comfy-panel-watchdog.service" in restore


def test_release_transaction_persists_durable_phase_markers(monkeypatch):
    module = load_module()
    calls = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240: calls.append(text) or "")
    transaction = {"root": "/tx/current"}
    for phase in ("prepared", "swapping", "committed", "rollback-failed"):
        module.write_transaction_phase(object(), transaction, phase)
    joined = "\n".join(calls)
    for phase in ("prepared", "swapping", "committed", "rollback-failed"):
        assert phase in joined
    assert "os.fsync" in joined
    assert "os.replace" in joined
    assert "0o600" in joined


def test_prepared_phase_fsyncs_stage_backup_and_manifest_first():
    source = SCRIPT.read_text(encoding="utf-8")
    stage = source.split("def stage_file_resilient", 1)[1].split("def backup_release", 1)[0]
    backup = source.split("def backup_release", 1)[1].split("def rollback_release", 1)[0]
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert "fsync_remote_file" in stage
    assert "fsync_remote_file" in backup
    assert "os.fsync" in backup
    assert deploy.index("release_manifest = backup_release") < deploy.index(
        'write_transaction_phase(client, transaction, "prepared")')


def test_deploy_records_each_transaction_phase():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy_body = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert 'write_transaction_phase(client, transaction, "prepared")' in deploy_body
    assert 'write_transaction_phase(client, transaction, "swapping")' in deploy_body
    assert 'write_transaction_phase(client, transaction, "committed")' in deploy_body
    assert 'write_transaction_phase(client, transaction, "rollback-failed")' in deploy_body


def test_release_requires_clean_git_tests_and_historical_e2e_records():
    module = load_module()
    text = SCRIPT.read_text(encoding="utf-8")
    assert "E2E_MANIFEST" in text
    assert "validate_e2e_manifest" in text
    assert "require_clean_git" in text
    assert "run_release_tests" in text
    assert module.KNOWN_BASELINE_SCRIPT_FAILURES == {}
    manifest = json.loads((ROOT / "audit" / "private_realism_workflows" / "e2e_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["successful_workflows"]) == 7
    assert all(row["status"] == "SUCCESS" for row in manifest["successful_workflows"])


def test_retro_creator_has_a_verified_cloud_e2e_release_gate():
    module = load_module()
    assert module.RETRO_CLOUD_E2E_MANIFEST == RETRO_CLOUD_E2E
    assert module.validate_retro_cloud_e2e_manifest() == []
    record = json.loads(RETRO_CLOUD_E2E.read_text(encoding="utf-8"))
    actual = record["authoritative_remote_job_record"]
    assert record["verification"] == "PASS"
    assert record["rh_task_id"] == "2098333420378148866"
    assert record["rh_coins"] == "6"
    assert actual["client_request_id"] == "retro-cloud-w04-32421-final"
    assert actual["status"] == "done" and actual["provider_status"] == "DONE"
    assert actual["workflow"] == "anima02"
    assert actual["style_id"] == "retro_manga_luxury"
    assert actual["trigger"] == "jt_style321_v1"
    assert actual["loras"] == {
        "LORA1": "09_style321_v1_step200.safetensors",
        "LORA2": "09_style321_v1_step200.safetensors",
    }
    assert actual["lora_strengths"] == {"LORA1": 0.4, "LORA2": 0.0}
    assert (actual["width"], actual["height"], actual["batch"], actual["hd"], actual["seed"]) == (768, 1024, 1, 0, 32421)
    assert record["artifact"]["sha256"] == "a11974ba1341a36c76499b815a8f84611303493594805d03e9fc26d87156b2da"
    assert record["visual_review"]["functional_style_evidence"] == "PASS"
    assert record["visual_review"]["strict_promotional_visual"] == "FAIL"


def test_retro_cloud_e2e_tampering_blocks_release(tmp_path, monkeypatch):
    module = load_module()
    record = json.loads(RETRO_CLOUD_E2E.read_text(encoding="utf-8"))
    record["authoritative_remote_job_record"]["lora_strengths"]["LORA1"] = 0.6
    tampered = tmp_path / "retro.json"
    tampered.write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(module, "RETRO_CLOUD_E2E_MANIFEST", tampered)
    errors = module.validate_retro_cloud_e2e_manifest()
    assert "retro cloud E2E LoRA mapping invalid" in errors
    decision = module.preflight_decision(
        complete_config(module),
        "class Handler:\n    def _auth(self):\n        return True\n",
        execute=True,
        allow_unauthenticated_public=True,
    )
    assert decision["ready"] is False
    assert "invalid retro creator cloud E2E" in decision["blockers"]


def visual_fixture():
    """Two shell commits: business assets fixed, visual assets free to move."""
    def shell(css, scene):
        return (f'<link href="/static/assets/app.{css}.css"><script type="module" src="/static/assets/main.111111111111.js">'
                f'</script><script>window.manifest={{"singularity":"/static/assets/workbench.{scene}.js"}}</script>').encode()

    def manifest(css, scene, extra=()):
        return json.dumps({
            "main": "/static/assets/main.111111111111.js",
            "singularity": f"/static/assets/workbench.{scene}.js",
            "pages": {"/": {"module": "/static/assets/index.222222222222.js",
                            "markup": "/static/assets/index.333333333333.html",
                            "css": f"/static/assets/index.{css}.css", "title": "JT"}},
            "assets": ["/static/assets/main.111111111111.js", "/static/assets/index.222222222222.js",
                       "/static/assets/index.333333333333.html", f"/static/assets/index.{css}.css",
                       f"/static/assets/app.{css}.css", f"/static/assets/workbench.{scene}.js", *extra],
        }).encode()

    files = {
        "tested": {"static/app.html": shell("aaaaaaaaaaaa", "bbbbbbbbbbbb"),
                   "static/app-manifest.json": manifest("aaaaaaaaaaaa", "bbbbbbbbbbbb"),
                   "static/assets/main.111111111111.js": b"main()", "static/assets/index.222222222222.js": b"page()",
                   "static/assets/index.333333333333.html": b"<form></form>",
                   "static/assets/index.aaaaaaaaaaaa.css": b"a{}", "static/assets/app.aaaaaaaaaaaa.css": b"b{}",
                   "static/assets/workbench.bbbbbbbbbbbb.js": b"render()"},
    }
    current = dict(files["tested"])
    current.update({"static/app.html": shell("cccccccccccc", "dddddddddddd"),
                    "static/app-manifest.json": manifest("cccccccccccc", "dddddddddddd"),
                    "static/assets/index.cccccccccccc.css": b"a{color:red}",
                    "static/assets/app.cccccccccccc.css": b"b{text-wrap:balance}",
                    "static/assets/workbench.dddddddddddd.js": b"render();still()"})
    files["current"] = current
    return files, manifest


def visual_show(files):
    def show(commit, path):
        if path not in files[commit]:
            raise OSError(path)
        return files[commit][path]
    return show


SCENE = b"render();still()"
REVIEWED_SCENE = frozenset({hashlib.sha256(SCENE).hexdigest()})
BACKSLASH = bytes([92])


def test_visual_only_frontend_change_accepts_styles_and_a_reviewed_scene():
    module = load_module()
    files, _ = visual_fixture()
    show = visual_show(files)
    assert module.visual_only_frontend_change("tested", "current", show=show, reviewed_scripts=REVIEWED_SCENE)
    current = files["current"]
    current["static/assets/app.cccccccccccc.css"] = (
        b'b{background:url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\'%3E%3C/svg%3E")}')
    assert module.visual_only_frontend_change("tested", "current", show=show, reviewed_scripts=REVIEWED_SCENE)
    files["tested"]["static/assets/app.aaaaaaaaaaaa.css"] = b"b{background:url(/static/assets/preview.111111111111.webp)}"
    current["static/assets/app.cccccccccccc.css"] = b"b{color:red;background:URL( '/static/assets/preview.111111111111.webp' )}"
    assert module.visual_only_frontend_change("tested", "current", show=show, reviewed_scripts=REVIEWED_SCENE)


@pytest.mark.parametrize("change", [
    "page-module", "main", "markup", "shell-text", "new-logic-asset", "missing-file",
    "unreviewed-scene", "edited-after-review", "same-path-overwrite",
    "style-api", "style-import", "style-external-spaced", "style-escape", "style-image-set", "style-src",
    "style-new-relative", "unreadable-tested-style",
    "style-comment-in-string", "style-url-in-string", "style-target-case", "style-image-function",
    "style-charset-shift",
])
def test_visual_only_frontend_change_rejects_business_drift_and_unproven_visuals(change):
    module = load_module()
    files, manifest = visual_fixture()
    current, reviewed = files["current"], REVIEWED_SCENE
    app_css, page_css = "static/assets/app.cccccccccccc.css", "static/assets/index.cccccccccccc.css"
    if change == "page-module":
        current["static/assets/index.222222222222.js"] = b"page();submit()"
    elif change == "main":
        current["static/assets/main.111111111111.js"] = b"main();other()"
    elif change == "markup":
        current["static/assets/index.333333333333.html"] = b"<form id=x></form>"
    elif change == "shell-text":
        current["static/app.html"] = current["static/app.html"].replace(b"<link", b"<link data-x")
    elif change == "new-logic-asset":
        current["static/app-manifest.json"] = manifest("cccccccccccc", "dddddddddddd",
                                                       ["/static/assets/helper.444444444444.js"])
        current["static/assets/helper.444444444444.js"] = b"helper()"
    elif change == "missing-file":
        del current["static/assets/index.222222222222.js"]
    elif change == "unreviewed-scene":
        reviewed = frozenset()
    elif change == "edited-after-review":
        current["static/assets/workbench.dddddddddddd.js"] = SCENE + b";document.forms[0].reset()"
    elif change == "same-path-overwrite":
        # The scene keeps its old hashed name but its bytes change.
        current["static/app-manifest.json"] = manifest("cccccccccccc", "bbbbbbbbbbbb")
        current["static/app.html"] = current["static/app.html"].replace(b"dddddddddddd", b"bbbbbbbbbbbb")
        current["static/assets/workbench.bbbbbbbbbbbb.js"] = b"render();tampered()"
    elif change == "style-api":
        current[app_css] = b"b{background:url(/api/jobs)}"
    elif change == "style-import":
        current[page_css] = b"@IMPORT 'theme.css';a{}"
    elif change == "style-external-spaced":
        current[app_css] = b"b{background:URL( https://example.test/x.png )}"
    elif change == "style-escape":
        current[app_css] = b"b{background:u" + BACKSLASH + b"72l(https://example.test/x.png)}"
    elif change == "style-image-set":
        current[app_css] = b"b{background:image-set('https://example.test/1.png' 1x)}"
    elif change == "style-src":
        current[app_css] = b"b{background:src('https://example.test/1.png')}"
    elif change == "style-new-relative":
        current[app_css] = b"b{background:url(/static/other.png)}"
    elif change == "unreadable-tested-style":
        files["tested"]["static/assets/app.aaaaaaaaaaaa.css"] = b"b{content:'" + BACKSLASH + b"201C'}"
    # Second Codex review (T261023-142143-2ae3): strings and comments are lexer states.
    elif change == "style-comment-in-string":
        current[app_css] = b'body{--a:"/*";background-image:url(https://example.test/new.png);--b:"*/"}'
    elif change == "style-url-in-string":
        current[app_css] = b"body{--a:'url(\"data:';background-image:url(https://example.test/new.png);--b:'\")'}"
    elif change == "style-target-case":
        files["tested"]["static/assets/app.aaaaaaaaaaaa.css"] = b"b{background:url(/static/a.png?v=a)}"
        current[app_css] = b"b{background:url(/static/a.png?v=A)}"
    elif change == "style-image-function":
        current[app_css] = b"b{background:image('https://example.test/a.png')}"
    # Third Codex review (T261023-142838-b6bf): ISO-2022-JP turns "@im ESC ( B port" into @import.
    elif change == "style-charset-shift":
        current[app_css] = b'@charset "iso-2022-jp";@im' + bytes([27]) + b'(Bport "/api/jobs";'  # ESC ( B returns to ASCII
    assert not module.visual_only_frontend_change("tested", "current", show=visual_show(files),
                                                  reviewed_scripts=reviewed)


def test_css_fetch_targets_reads_nested_data_uris_and_fails_closed():
    module = load_module()
    css = (b"/* url(http://commented.test) */a{background:url(\"data:image/svg+xml,%3Csvg%3E%3Cuse "
           b"href='url(%23g)'/%3E%3C/svg%3E\")}b{mask:url( /static/x.webp )}")
    assert module.css_fetch_targets(css) == [
        "data:image/svg+xml,%3Csvg%3E%3Cuse href='url(%23g)'/%3E%3C/svg%3E", "/static/x.webp"]
    # Strings and comments are lexer states: neither hides nor invents a url().
    assert module.css_fetch_targets(
        b'body{--a:"/*";background-image:url(https://example.test/new.png);--b:"*/"}') == [
        "https://example.test/new.png"]
    assert module.css_fetch_targets(
        b"body{--a:'url(\"data:';background-image:URL(https://example.test/new.png);--b:'\")'}") == [
        "https://example.test/new.png"]
    assert module.css_fetch_targets(b"a{background:url(/static/A.png?v=B)}b{x:myurl(y)}") == ["/static/A.png?v=B"]
    for unreadable in (b"a{background:url('x.png)}", b"a{background:url(x.png}", b"a{background:url(\"x\" y)}",
                       b"@import url(a.css);", b"@IMPORT 'a.css';", b"a{background:-webkit-image-set(url(a.png) 1x)}",
                       b"a{background:image('a.png')}", b"a{background:-webkit-cross-fade(url(a.png),url(b.png),50%)}",
                       b"a{content:'unterminated}", b"/* never closed",
                       b'@charset "utf-8";a{}', b"a{}" + bytes([27]) + b"(B", b"a{}" + bytes([0]),
                       bytes([0xFF, 0xFE]) + "a{}".encode("utf-16-le"),
                       b"a{content:'" + BACKSLASH + b"75rl'}"):
        assert module.css_fetch_targets(unreadable) is None, unreadable


def test_the_current_scene_script_is_a_reviewed_one():
    """Changing the scene needs a reviewed pin; hashed asset names are sha256 prefixes."""
    module = load_module()
    manifest = json.loads((ROOT / "static/app-manifest.json").read_text(encoding="utf-8"))
    scene = next(path for path in manifest["assets"] if "/workbench." in path)
    assert scene.split(".")[-2] in {digest[:12] for digest in module.REVIEWED_VISUAL_SCRIPTS_SHA256}


def test_visual_only_rule_never_classifies_business_assets_as_visual():
    module = load_module()
    manifest = json.loads((ROOT / "static/app-manifest.json").read_text(encoding="utf-8"))
    visual = {path.rsplit("/", 1)[1].split(".")[0] for path in manifest["assets"]
              if module.VISUAL_FRONTEND_ASSET.fullmatch(path)}
    business = {"main", "router", "api", "account", "account-storage", "page-scope", "membership-admin",
                "retired-upload-storage", "index", "realism", "video", "login-scene", "accretion-layout"}
    business_paths = [path for path in manifest["assets"]
                      if path.rsplit("/", 1)[1].split(".")[0] in business and not path.endswith(".css")]
    assert business_paths and not [path for path in business_paths if module.VISUAL_FRONTEND_ASSET.fullmatch(path)]
    assert not [path for path in manifest["assets"] if "/style-" in path and module.VISUAL_FRONTEND_ASSET.fullmatch(path)]
    assert {"workbench", "shaders", "appearance", "preview"} <= visual


def test_av1_upload_exception_rejects_other_commits_and_payloads():
    module = load_module()
    assert not module.reviewed_av1_upload_patch('tested', 'HEAD', module.REVIEWED_AV1_UPLOAD_RUNTIME_SHA256)
    assert not module.reviewed_av1_upload_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, 'HEAD', '0' * 64)


# 2026-11-11: owner-approved offline pin for the Studio v2 branch (UI stages 1-6, admin code
# login, concurrency-slot release). Only the pinned commit's bytes pass.
# Re-pinned 2026-11-11 (owner: 加登记并发布): navigation, creator library, sidebar badges.
# 2026-11-12 (owner: 改登记并发布): stylesheet-only sidebar order and icon on top of c9e6631.
# 2026-11-12 (owner: 改登记并发布): second batch (lightbox, sticky banner, creator clear, showcase) on top of 8e79a90.
# 2026-11-12 (owner: 改登记并发布): creator style cards join showcase management on top of 646f203.
# 2026-11-12 (owner: 改登记并发布): lightbox fit, clearable unconfirmed failures, administrator refund.
# 2026-11-12 (owner: 改登记并发布): creator banner without subtitle, live hole mirror.
STUDIO_V2_HEAD = 'dd8fd00f8ef4f855836d24db8fc7417ce53249ba'


def test_studio_v2_exception_accepts_only_the_reviewed_commit():
    module = load_module()
    tested = module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT
    assert module.reviewed_studio_v2_patch(tested, STUDIO_V2_HEAD)
    assert not module.reviewed_studio_v2_patch('unreviewed-canary', STUDIO_V2_HEAD)
    # An earlier branch commit carries a different frontend; the last release lacks the whole branch.
    assert not module.reviewed_studio_v2_patch(tested, '63c009fba868b1da8db39e253d28fe3476a6599b')
    assert not module.reviewed_studio_v2_patch(tested, 'be20376e1f6cf0e57f3e85f35aa2d556d0748df4')  # the first pin
    assert not module.reviewed_studio_v2_patch(tested, 'c9e6631d6cc22f3e5efe597c9c16e23db0842b11')  # the second pin
    assert not module.reviewed_studio_v2_patch(tested, '8e79a90be97c891dde12485447715df6c471e059')  # the third pin
    assert not module.reviewed_studio_v2_patch(tested, '646f203a77f3cc03e3cce190f0bbb0ef71fec714')  # the fourth pin
    assert not module.reviewed_studio_v2_patch(tested, '39465e56e1e7c62091b6d0d32e98a4fdf2cebfb9')  # the fifth pin
    assert not module.reviewed_studio_v2_patch(tested, '6f64127e88d9f2ce52075d2a670b212cdecfda92')  # the sixth pin
    assert not module.reviewed_studio_v2_patch(tested, 'a826f3a47367d5617726b1a7c20b2002898bf1de')


def test_studio_v2_historical_frontend_pin_survives_a_different_checkout_build(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (
        'static/app.html', 'static/app-manifest.json', 'static/assets/unreviewed-new-build.js',
    ))
    frontend = module.git_frontend_payload_files(STUDIO_V2_HEAD)
    assert frontend[:2] == ('static/app.html', 'static/app-manifest.json')
    assert 'static/assets/unreviewed-new-build.js' not in frontend
    assert module.git_runtime_payload_sha256(STUDIO_V2_HEAD, files=frontend) == (
        '0fefa59697d9d1f4db46cb201a2819fc38b1af95f5c47e1c12fa6bd74ec60cf0')
    assert module.REVIEWED_STUDIO_V2_FRONTEND_SHA256 == (
        '0fefa59697d9d1f4db46cb201a2819fc38b1af95f5c47e1c12fa6bd74ec60cf0')
    assert module.reviewed_studio_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_V2_HEAD)


def mock_historical_frontend_git(monkeypatch, module, manifest, tree_paths):
    from types import SimpleNamespace
    commit = 'a' * 40

    def check_output(args, **kwargs):
        assert kwargs['cwd'] == module.BASE
        if args == ['git', 'show', commit + ':static/app-manifest.json']:
            return json.dumps(manifest).encode('utf-8')
        assert args == ['git', 'ls-tree', '-r', '-z', '--name-only', commit, '--', 'static/assets']
        return ''.join(path + '\0' for path in tree_paths)

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(
        **{**vars(subprocess), 'check_output': check_output}))
    return commit


def test_historical_frontend_payload_covers_the_exact_tree_in_stable_order(monkeypatch):
    module = load_module()
    commit = mock_historical_frontend_git(monkeypatch, module,
        {'assets': ['/static/assets/z.js', '/static/assets/a.css']},
        ['static/assets/z.js', 'static/assets/a.css'])
    assert module.git_frontend_payload_files(commit) == (
        'static/app.html', 'static/app-manifest.json', 'static/assets/a.css', 'static/assets/z.js')


@pytest.mark.parametrize('manifest,tree_paths', [
    ({'assets': ['/static/assets/a.js']}, ['static/assets/a.js', 'static/assets/unlisted.js']),
    ({'assets': ['/static/assets/a.js', '/static/assets/missing.js']}, ['static/assets/a.js']),
    ({'assets': ['/static/assets/a.js', '/static/assets/a.js']}, ['static/assets/a.js']),
    ({'assets': ['/static/assets/a.js']}, ['static/assets/a.js', 'static/assets/a.js']),
    ({'assets': []}, []),
    ({'assets': '/static/assets/a.js'}, ['static/assets/a.js']),
    ({'assets': [None]}, ['static/assets/a.js']),
    ({'assets': ['static/assets/a.js']}, ['static/assets/a.js']),
    ({'assets': ['//static/assets/a.js']}, ['static/assets/a.js']),
    ({'assets': ['/static/assets/../server.py']}, ['static/assets/../server.py']),
    ({'assets': ['/static/assets/a.js?other=1']}, ['static/assets/a.js?other=1']),
    ({'assets': ['/static/assets/a.js#other']}, ['static/assets/a.js#other']),
    ({'assets': ['/static/assets/%2e%2e']}, ['static/assets/%2e%2e']),
    ({'assets': ['/static/assets/a\\b.js']}, ['static/assets/a\\b.js']),
    ({'assets': ['/static/assets/a.js']}, ['static/assets/nested/a.js']),
], ids=['unlisted-tree-asset', 'missing-tree-asset', 'duplicate-manifest', 'duplicate-tree',
        'empty-assets', 'non-list-assets', 'non-string-asset', 'relative-url', 'double-slash',
        'traversal', 'query', 'fragment', 'encoded-path', 'backslash', 'nested-tree-path'])
def test_historical_frontend_payload_rejects_incomplete_or_invalid_inventory(monkeypatch, manifest, tree_paths):
    module = load_module()
    commit = mock_historical_frontend_git(monkeypatch, module, manifest, tree_paths)
    with pytest.raises(RuntimeError, match='frontend'):
        module.git_frontend_payload_files(commit)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', lambda *a, **k: module.REVIEWED_STUDIO_V2_RUNTIME_SHA256)
    assert not module.reviewed_studio_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, commit)


def test_studio_v2_rejects_an_unreviewed_frontend_even_with_a_complete_commit_inventory(monkeypatch):
    module = load_module()
    assets = ['static/assets/unreviewed-new-build.js']
    manifest = {'assets': ['/' + path for path in assets]}
    commit = mock_historical_frontend_git(monkeypatch, module, manifest, assets)
    payloads = {
        'static/app.html': b'<script src="/static/assets/unreviewed-new-build.js"></script>',
        'static/app-manifest.json': json.dumps(manifest).encode('utf-8'),
        assets[0]: b'window.unreviewedBuild = true;',
    }
    checked = []

    def digest(candidate, **kwargs):
        assert candidate == commit
        files = kwargs['files']
        if files == module.NATIVE_RUNTIME_PAYLOAD_FILES:
            return module.REVIEWED_STUDIO_V2_RUNTIME_SHA256
        checked.append(files)
        return module.framed_v1_payload_sha256({path: payloads[path] for path in files})

    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_studio_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, commit)
    assert checked == [('static/app.html', 'static/app-manifest.json', *assets)]


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_studio_v2_exception_rejects_drift(monkeypatch, changed_payload):
    module = load_module()
    original = module.git_runtime_payload_sha256
    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_studio_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_V2_HEAD)


# 2026-11-13: ca39edc renamed two hashed assets, so the live checkout's deployed path set is no longer
# feeadca's. The feeadca exception is checked against feeadca's own path set.
FEEADCA_ASSET_RENAMES = {
    'static/assets/accretion-layout.c480da51d1a8.js': 'static/assets/accretion-layout.a830549b14d2.js',
    'static/assets/main.1e3cca45d737.js': 'static/assets/main.e35a598eb5ca.js',
}


PRE_H3_POSE_EXTRA_PATHS = ('h3_pose_workflow.py',)

PRE_STOCKING_EXTRA_PATHS = (
    'stocking_workflow.py',
    'static/previews/realism-anime-stocking.webp',
    'static/previews/realism-anime-stocking.thumb.webp',
    'static/assets/preview.569258e1d3b5.webp',
    'static/assets/preview.7c3b763747f5.webp',
)

# 05d0761 rebuilt bundles for V6 stocking material chips (new name: earlier name).
STOCKING_RENDER_ASSET_RENAMES = {
    'static/assets/index.767a18d96bf2.js': 'static/assets/index.273f448fbe5e.js',
    'static/assets/index.48a03429e8ed.css': 'static/assets/index.c48d12461927.css',
    'static/assets/index.971e7be9bd09.html': 'static/assets/index.6abf1d55badb.html',
    'static/assets/realism.16b11962c758.js': 'static/assets/realism.be84834193c1.js',
    'static/assets/realism.a4644dde82a0.css': 'static/assets/realism.324a3f833215.css',
    'static/assets/video.acdcf0943b24.css': 'static/assets/video.5b760a78b160.css',
}

# 3764ebb rebuilt the video/realism bundles for built-in prompt presets (new name: earlier name).
PROMPT_PRESETS_ASSET_RENAMES = {
    'static/assets/realism.324a3f833215.css': 'static/assets/realism.641e6d08df39.css',
    'static/assets/realism.be84834193c1.js': 'static/assets/realism.70ee2c91c583.js',
    'static/assets/video.066b9b3190df.js': 'static/assets/video.73d84874ba46.js',
    'static/assets/video.5b760a78b160.css': 'static/assets/video.5cef5d35115c.css',
}


# dea675f rebuilt & compacted the creator/realism/video bundles for top-level #spb stocking chip init (new name: earlier name).
STOCKING_SPB_FIX_ASSET_RENAMES = {
    'static/assets/index.3f2e36bdf433.js': 'static/assets/index.767a18d96bf2.js',
    'static/assets/index.ec4a4365c943.html': 'static/assets/index.971e7be9bd09.html',
    'static/assets/index.1e4168065951.css': 'static/assets/index.48a03429e8ed.css',
    'static/assets/realism.13623ab5cda4.html': 'static/assets/realism.941f432e4581.html',
    'static/assets/realism.90bae83f95e1.css': 'static/assets/realism.a4644dde82a0.css',
    'static/assets/video.9f06c631d109.css': 'static/assets/video.acdcf0943b24.css',
}


STOCKING_PREVIEW_COMPARE_ASSET_RENAMES = {
    'static/assets/accretion-layout.3d851109b1bb.js': 'static/assets/accretion-layout.c480da51d1a8.js',
    'static/assets/index.75aaea3eddae.css': 'static/assets/index.1e4168065951.css',
    'static/assets/main.f7b6647e226a.js': 'static/assets/main.1e3cca45d737.js',
    'static/assets/realism.f1723abd1ad8.css': 'static/assets/realism.90bae83f95e1.css',
    'static/assets/video.46d185e71276.css': 'static/assets/video.9f06c631d109.css',
}


STOCKING_V7_MASK_ASSET_RENAMES = {
    'static/assets/index.70e5b27355ba.js': 'static/assets/index.3f2e36bdf433.js',
    'static/assets/index.f93359787eaa.html': 'static/assets/index.ec4a4365c943.html',
}


SPEED_UX_BATCH1_ASSET_RENAMES = {
    'static/assets/accretion-layout.dcbee6c855ad.js': 'static/assets/accretion-layout.3d851109b1bb.js',
    'static/assets/app.a4cdf0099130.css': 'static/assets/app.320c8b6c7af1.css',
    'static/assets/index.0e5c5d51f461.css': 'static/assets/index.75aaea3eddae.css',
    'static/assets/index.9669faf15254.js': 'static/assets/index.70e5b27355ba.js',
    'static/assets/main.b094cca2cad4.js': 'static/assets/main.f7b6647e226a.js',
    'static/assets/media-actions.963c46b5a22f.js': 'static/assets/media-actions.0a82ff6d633e.js',
    'static/assets/realism.77642efa5f5c.js': 'static/assets/realism.8cf4fe3e8d46.js',
    'static/assets/realism.8b5abf0bbf36.css': 'static/assets/realism.f1723abd1ad8.css',
    'static/assets/video.e4e69efffbb8.js': 'static/assets/video.7f0ffbf3cdbb.js',
    'static/assets/video.ea072ee30695.css': 'static/assets/video.46d185e71276.css',
}


GPU_QUEUE_STATUS_QWEN21_ASSET_RENAMES = {
    'static/assets/accretion-layout.6a3694cf6f9e.js': 'static/assets/accretion-layout.bb9e4efe12d2.js',
    'static/assets/app.157a3dfe37ec.css': 'static/assets/app.c90001623666.css',
    'static/assets/index.be83ebf03cc1.js': 'static/assets/index.eccc2cec25c4.js',
    'static/assets/main.3319cc6bbb06.js': 'static/assets/main.21d12a0ff81a.js',
    'static/assets/media-actions.4bae07f8db05.js': 'static/assets/media-actions.f50a004b4926.js',
    'static/assets/realism.6a6e99a99980.js': 'static/assets/realism.77642efa5f5c.js',
    'static/assets/realism.9634e3a6bad9.css': 'static/assets/realism.090bfe8bcff0.css',
}


def pre_gpu_queue_status_qwen21_paths(module):
    """Candidates before d2af617 added GPU FIFO queue, running cancel, fail-fast, status pill, and Qwen 2.1."""
    return tuple(GPU_QUEUE_STATUS_QWEN21_ASSET_RENAMES.get(path, path) for path in module.RELEASE_RELATIVE_PATHS)


def use_creator_none_option_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_gpu_queue_status_qwen21_paths(module))


CREATOR_NONE_OPTION_ASSET_RENAMES = {
    'static/assets/index.eccc2cec25c4.js': 'static/assets/index.bd107ddccb66.js',
}


def pre_creator_none_option_paths(module):
    """Candidates before 0a62686 added runtime none-option support for original & sketch_repro styles."""
    return tuple(CREATOR_NONE_OPTION_ASSET_RENAMES.get(path, path) for path in pre_gpu_queue_status_qwen21_paths(module))


def use_sketch_repro_style_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_creator_none_option_paths(module))


SKETCH_REPRO_STYLE_ASSET_RENAMES = {
    'static/assets/index.3acc4fbe6f45.html': 'static/assets/index.43d1d5806797.html',
    'static/assets/index.bd107ddccb66.js': 'static/assets/index.00b0ba8cd8b3.js',
}


def pre_sketch_repro_style_paths(module):
    """Candidates before c690fec added standalone sketch_repro preset and rebuilt creator bundles."""
    return tuple(SKETCH_REPRO_STYLE_ASSET_RENAMES.get(path, path) for path in pre_creator_none_option_paths(module))


def use_gpu_video_h3_pose_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_sketch_repro_style_paths(module))


GPU_VIDEO_H3_POSE_ASSET_RENAMES = {
    'static/assets/video.82f4ad09f496.js': 'static/assets/video.036e4309fbbf.js',
    'static/assets/video.c8605cf043e9.css': 'static/assets/video.ee9e8f9a89d1.css',
}


def pre_gpu_video_h3_pose_paths(module):
    """Candidates before f2cfbd4 connected h3_pose video workflow to the cloud GPU instance."""
    return tuple(GPU_VIDEO_H3_POSE_ASSET_RENAMES.get(path, path) for path in pre_sketch_repro_style_paths(module))


def use_gpu_instance_and_original_styles_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_gpu_video_h3_pose_paths(module))


GPU_INSTANCE_AND_ORIGINAL_STYLES_ASSET_RENAMES = {
    'static/assets/accretion-layout.bb9e4efe12d2.js': 'static/assets/accretion-layout.6009bf768051.js',
    'static/assets/index.00b0ba8cd8b3.js': 'static/assets/index.8def222c9675.js',
    'static/assets/index.43d1d5806797.html': 'static/assets/index.40b1d0ddafbc.html',
    'static/assets/index.f335126e0a17.css': 'static/assets/index.fbfcae1bd836.css',
    'static/assets/main.21d12a0ff81a.js': 'static/assets/main.8a21e39ce364.js',
    'static/assets/realism.090bfe8bcff0.css': 'static/assets/realism.c837a857e0ef.css',
    'static/assets/video.ee9e8f9a89d1.css': 'static/assets/video.260c2f6bf5b6.css',
}


def pre_gpu_instance_and_original_styles_paths(module):
    """Candidates before b515bc6 fixed original styles picker & added the cloud GPU instance ('gpu') channel."""
    return tuple(GPU_INSTANCE_AND_ORIGINAL_STYLES_ASSET_RENAMES.get(path, path) for path in pre_gpu_video_h3_pose_paths(module))


def use_creator_24h_preview_resilience_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_gpu_instance_and_original_styles_paths(module))


CREATOR_24H_PREVIEW_RESILIENCE_ASSET_RENAMES = {
    'static/assets/accretion-layout.6009bf768051.js': 'static/assets/accretion-layout.ff27e61842f6.js',
    'static/assets/app.c90001623666.css': 'static/assets/app.2237c83e43d6.css',
    'static/assets/index.fbfcae1bd836.css': 'static/assets/index.e313983b989d.css',
    'static/assets/main.8a21e39ce364.js': 'static/assets/main.b785778e0d3e.js',
    'static/assets/media-actions.f50a004b4926.js': 'static/assets/media-actions.9a2e9d606920.js',
    'static/assets/realism.c837a857e0ef.css': 'static/assets/realism.95ea9ff104dd.css',
    'static/assets/video.036e4309fbbf.js': 'static/assets/video.e4e69efffbb8.js',
    'static/assets/video.260c2f6bf5b6.css': 'static/assets/video.ca58d1da300f.css',
}


def pre_creator_24h_preview_resilience_paths(module):
    """Candidates before df90013 shipped 24h Creator pagination, COS preview & video playback resilience."""
    return tuple(CREATOR_24H_PREVIEW_RESILIENCE_ASSET_RENAMES.get(path, path) for path in pre_gpu_instance_and_original_styles_paths(module))


def use_creator_queue_batch3_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_creator_24h_preview_resilience_paths(module))


CREATOR_QUEUE_BATCH3_ASSET_RENAMES = {
    'static/assets/accretion-layout.ff27e61842f6.js': 'static/assets/accretion-layout.c02a46ca2339.js',
    'static/assets/index.e313983b989d.css': 'static/assets/index.5d16776b8b1f.css',
    'static/assets/index.8def222c9675.js': 'static/assets/index.4ca01a336bfa.js',
    'static/assets/main.b785778e0d3e.js': 'static/assets/main.323cac6113b2.js',
    'static/assets/media-actions.9a2e9d606920.js': 'static/assets/media-actions.964e680328ca.js',
    'static/assets/realism.95ea9ff104dd.css': 'static/assets/realism.9c513ecb66b5.css',
    'static/assets/video.ca58d1da300f.css': 'static/assets/video.2eb528b59804.css',
}


def pre_creator_queue_batch3_paths(module):
    """Candidates before 5b20ff6 shipped Batch 3 Creator cloud generation & single-refine queue."""
    return tuple(CREATOR_QUEUE_BATCH3_ASSET_RENAMES.get(path, path) for path in pre_creator_24h_preview_resilience_paths(module))


def use_stocking_inline_card_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_creator_queue_batch3_paths(module))


STOCKING_INLINE_CARD_ASSET_RENAMES = {
    'static/assets/accretion-layout.c02a46ca2339.js': 'static/assets/accretion-layout.7544835387cc.js',
    'static/assets/index.5d16776b8b1f.css': 'static/assets/index.7baa69a7215b.css',
    'static/assets/main.323cac6113b2.js': 'static/assets/main.dbd8513bed29.js',
    'static/assets/media-actions.964e680328ca.js': 'static/assets/media-actions.b14b2dc2c61b.js',
    'static/assets/realism.9c513ecb66b5.css': 'static/assets/realism.8b5abf0bbf36.css',
    'static/assets/video.2eb528b59804.css': 'static/assets/video.ea072ee30695.css',
}


def pre_stocking_inline_card_paths(module):
    """Candidates before 7684b43 shipped in-card stocking refine switching & lightbox version paging."""
    return tuple(STOCKING_INLINE_CARD_ASSET_RENAMES.get(path, path) for path in pre_creator_queue_batch3_paths(module))


def use_stocking_qwen21_batch2_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_stocking_inline_card_paths(module))


STOCKING_QWEN21_BATCH2_ASSET_RENAMES = {
    'static/assets/accretion-layout.7544835387cc.js': 'static/assets/accretion-layout.dcbee6c855ad.js',
    'static/assets/app.2237c83e43d6.css': 'static/assets/app.a4cdf0099130.css',
    'static/assets/index.40b1d0ddafbc.html': 'static/assets/index.f93359787eaa.html',
    'static/assets/index.4ca01a336bfa.js': 'static/assets/index.9669faf15254.js',
    'static/assets/index.7baa69a7215b.css': 'static/assets/index.0e5c5d51f461.css',
    'static/assets/main.dbd8513bed29.js': 'static/assets/main.b094cca2cad4.js',
    'static/assets/media-actions.b14b2dc2c61b.js': 'static/assets/media-actions.963c46b5a22f.js',
}


def pre_stocking_qwen21_batch2_paths(module):
    """Candidates before 409b85c shipped Batch 2 Qwen 2.1 Macro stocking & single-image refine."""
    return tuple(STOCKING_QWEN21_BATCH2_ASSET_RENAMES.get(path, path) for path in pre_stocking_inline_card_paths(module))


def use_speed_ux_batch1_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_stocking_qwen21_batch2_paths(module))


def pre_speed_ux_batch1_paths(module):
    """Candidates before 7220a8e shipped Batch 1 speed & UX improvements."""
    return tuple(SPEED_UX_BATCH1_ASSET_RENAMES.get(path, path) for path in pre_stocking_qwen21_batch2_paths(module))


def use_stocking_v7_mask_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_speed_ux_batch1_paths(module))


def pre_stocking_v7_mask_paths(module):
    """Candidates before 925a044 shipped the V7 masked stocking strength UI."""
    return tuple(STOCKING_V7_MASK_ASSET_RENAMES.get(path, path) for path in pre_speed_ux_batch1_paths(module))


def use_stocking_preview_compare_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_stocking_v7_mask_paths(module))


def pre_stocking_preview_compare_paths(module):
    """Candidates before fc96ada changed the preview and comparison assets."""
    return tuple(STOCKING_PREVIEW_COMPARE_ASSET_RENAMES.get(path, path) for path in pre_stocking_v7_mask_paths(module))


def use_stocking_spb_fix_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_stocking_preview_compare_paths(module))


def pre_stocking_spb_fix_paths(module):
    """Candidates before 049d6db shipped the creator bundle under its new name."""
    return tuple(STOCKING_SPB_FIX_ASSET_RENAMES.get(path, path) for path in pre_stocking_preview_compare_paths(module))


def use_h3_pose_v2_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_stocking_spb_fix_paths(module))


# 4c6acdb rebuilt the video/realism bundles for the merged h3_pose entry (new name: earlier name).
H3_POSE_V2_ASSET_RENAMES = {
    'static/assets/realism.8cf4fe3e8d46.js': 'static/assets/realism.16b11962c758.js',
    'static/assets/video.7f0ffbf3cdbb.js': 'static/assets/video.066b9b3190df.js',
}


def pre_h3_pose_v2_paths(module):
    """Candidates before 4c6acdb shipped the video/realism bundles under their new names."""
    return tuple(H3_POSE_V2_ASSET_RENAMES.get(path, path) for path in pre_stocking_spb_fix_paths(module))


def use_stocking_render_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_h3_pose_v2_paths(module))


def pre_stocking_paths(module):
    """Candidates before 3cc1527 shipped the V6 stocking module, previews and rebuilt bundles."""
    return tuple(STOCKING_RENDER_ASSET_RENAMES.get(path, path)
                 for path in pre_h3_pose_v2_paths(module) if path not in PRE_STOCKING_EXTRA_PATHS)


def use_prompt_presets_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_stocking_paths(module))


def pre_prompt_presets_paths(module):
    """Candidates before 3764ebb shipped the video/realism bundles under their earlier names."""
    return tuple(PROMPT_PRESETS_ASSET_RENAMES.get(path, path) for path in pre_stocking_paths(module))


def use_h3_pose_paths(monkeypatch, module):
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', pre_prompt_presets_paths(module))


def use_pre_h3_pose_paths(monkeypatch, module):
    """Historical candidates predate the h3_pose_workflow.py runtime module."""
    paths = tuple(path for path in pre_prompt_presets_paths(module) if path not in PRE_H3_POSE_EXTRA_PATHS)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', paths)


def use_feeadca_paths(monkeypatch, module):
    paths = tuple(FEEADCA_ASSET_RENAMES.get(path, path) for path in pre_prompt_presets_paths(module)
                  if path not in PRE_H3_POSE_EXTRA_PATHS)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', paths)


STUDIO_BUGFIX_HEAD = 'feeadcaa2dac1294bcddbbfe18e6c07beef5df5f'


def test_studio_bugfix_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_feeadca_paths(monkeypatch, module)
    assert module.REVIEWED_STUDIO_BUGFIX_COMMIT == STUDIO_BUGFIX_HEAD
    assert module.REVIEWED_STUDIO_BUGFIX_RUNTIME_SHA256 == (
        '9e121b6714935d35dc99d29939a1c6aec2c728be0fb03434274bb989023dd679')
    assert module.REVIEWED_STUDIO_BUGFIX_FRONTEND_SHA256 == (
        'c8786fe06f441b28e79a1d67dc76fb8df93bca1123131cbf7571761b72dbf80b')
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STUDIO_BUGFIX_RELEASE_PATHS_SHA256 == (
        'e281316262e089267ad3864337c4287bdc1285f527e130a6492d42fb98533bd6')
    assert module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD)
    assert not module.reviewed_studio_bugfix_patch('unreviewed-canary', STUDIO_BUGFIX_HEAD)


@pytest.mark.parametrize('current', [STUDIO_V2_HEAD, 'HEAD', 'feeadca', 'A' * 40, 'a' * 39, None])
def test_studio_bugfix_exception_rejects_old_or_noncanonical_commits(monkeypatch, current):
    module = load_module()
    monkeypatch.setattr(module, 'git_runtime_payload_sha256',
                        lambda *a, **k: pytest.fail('an unreviewed ancestor must not reach payload acceptance'))
    assert not module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_studio_bugfix_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)

    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD)


@pytest.mark.parametrize('inventory_change', ['missing-manifest', 'empty', 'illegal', 'duplicate', 'omitted-asset'])
def test_studio_bugfix_exception_rejects_invalid_frontend_inventory(monkeypatch, inventory_change):
    from types import SimpleNamespace
    module = load_module()
    original = module.subprocess.check_output
    manifest_command = ['git', 'show', STUDIO_BUGFIX_HEAD + ':static/app-manifest.json']

    def check_output(args, **kwargs):
        if args != manifest_command:
            return original(args, **kwargs)
        if inventory_change == 'missing-manifest':
            raise subprocess.CalledProcessError(128, args, stderr=b'manifest absent')
        manifest = json.loads(original(args, **kwargs))
        if inventory_change == 'empty':
            manifest['assets'] = []
        elif inventory_change == 'illegal':
            manifest['assets'].append('/static/assets/../server.py')
        elif inventory_change == 'duplicate':
            manifest['assets'].append(manifest['assets'][0])
        else:
            manifest['assets'].pop()
        return json.dumps(manifest).encode('utf-8')

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(
        **{**vars(subprocess), 'check_output': check_output}))
    assert not module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD)


@pytest.mark.parametrize('path_change', ['added', 'removed', 'duplicate'])
def test_studio_bugfix_exception_rejects_deployment_path_set_drift(monkeypatch, path_change):
    module = load_module()
    paths = module.RELEASE_RELATIVE_PATHS
    if path_change == 'removed':
        paths = tuple(path for path in paths if path != 'membership_http.py')
    else:
        paths = (*paths, 'unreviewed_server_module.py' if path_change == 'added' else paths[0])
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', paths)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256',
                        lambda *a, **k: pytest.fail('changed deployment inventory must fail before payload acceptance'))
    assert not module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD)


@pytest.mark.parametrize('returncode', [1, 128], ids=['non-native-module-drift', 'diff-cannot-be-proven'])
def test_studio_bugfix_exception_covers_deployed_modules_outside_native_payload(monkeypatch, returncode):
    from types import SimpleNamespace
    module = load_module()
    use_feeadca_paths(monkeypatch, module)
    non_native_module = 'membership_http.py'
    assert non_native_module in module.RELEASE_RELATIVE_PATHS
    assert non_native_module not in module.NATIVE_RUNTIME_PAYLOAD_FILES
    expected = ['git', 'diff', '--quiet', STUDIO_BUGFIX_HEAD, STUDIO_BUGFIX_HEAD,
                '--', *module.RELEASE_RELATIVE_PATHS]
    original = module.subprocess.run
    checked = []

    def run(args, **kwargs):
        if args == expected:
            checked.append(args)
            return subprocess.CompletedProcess(args, returncode, stdout=b'', stderr=b'')
        return original(args, **kwargs)

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(**{**vars(subprocess), 'run': run}))
    assert not module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD)
    assert len(checked) == 1
    assert non_native_module in checked[0][checked[0].index('--') + 1:]


@pytest.mark.parametrize('changed_paths,accepted', [
    (['tools/deploy_realism_release.py', 'README.md', 'tests/test_realism_deploy_contract.py',
      'docs/review-before.md', 'docs/review-after.md'], True),
    (['sources/image_edit_business.js'], False),
    (['frontend/membership-admin.js'], False),
    (['build_realism_workbench.py'], False),
    (['workbench_task_runtime.py'], False),
    (['tools/deploy_other_release.py'], False),
    (['sources/old-business.js', 'docs/moved-business.js'], False),
    (['docs/old-notes.js', 'sources/new-business.js'], False),
], ids=['review-tests-docs-only', 'business-source', 'frontend-source', 'builder-source',
        'runtime-builder-helper', 'unreviewed-tool', 'rename-out-of-business', 'rename-into-business'])
def test_studio_bugfix_exception_limits_followup_changes_to_review_paths(monkeypatch, changed_paths, accepted):
    from types import SimpleNamespace
    module = load_module()
    use_feeadca_paths(monkeypatch, module)
    expected = ['git', 'diff', '--name-only', '-z', '--no-renames',
                STUDIO_BUGFIX_HEAD, STUDIO_BUGFIX_HEAD, '--']
    original = module.subprocess.check_output
    checked = []

    def check_output(args, **kwargs):
        if args == expected:
            checked.append(args)
            # --no-renames must expose both the removed and added path. A move
            # into docs or tests must not hide a change to a business source.
            return ''.join(path + '\0' for path in changed_paths).encode('utf-8')
        return original(args, **kwargs)

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(
        **{**vars(subprocess), 'check_output': check_output}))
    assert module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD) is accepted
    assert len(checked) == 1


IMAGE_RETRY_HEAD = 'ca39edc4d1c741762ae97a5379363036f9b1f084'


def test_studio_image_retry_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    assert module.REVIEWED_STUDIO_IMAGE_RETRY_COMMIT == IMAGE_RETRY_HEAD
    assert module.REVIEWED_STUDIO_IMAGE_RETRY_RUNTIME_SHA256 == (
        '9e121b6714935d35dc99d29939a1c6aec2c728be0fb03434274bb989023dd679')
    assert module.REVIEWED_STUDIO_IMAGE_RETRY_FRONTEND_SHA256 == (
        '988d4b12bf45867dab7a6d8d8d22e38aa5c1c7a93db1e8e61ef4842de107a48a')
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STUDIO_IMAGE_RETRY_RELEASE_PATHS_SHA256 == (
        'b5008c42953306712bd05bbfb529c2c1ec62f658c5f9d11af8533679eb95bf14')
    assert module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD)
    assert not module.reviewed_studio_image_retry_patch('unreviewed-canary', IMAGE_RETRY_HEAD)


@pytest.mark.parametrize('current', [
    STUDIO_V2_HEAD, STUDIO_BUGFIX_HEAD,
    'c941c6ee454000ab4bcf929664eb3968c0aa74ae',  # superseded 415-as-gone business candidate
    '00c38a2083263dd421c34435f8e68258538a114f',  # its unfinished registration
    'HEAD', 'ca39edc', 'A' * 40, 'a' * 39, None,
])
def test_studio_image_retry_exception_rejects_old_or_noncanonical_commits(monkeypatch, current):
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256',
                        lambda *a, **k: pytest.fail('an unreviewed ancestor must not reach payload acceptance'))
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_studio_image_retry_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)

    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD)


@pytest.mark.parametrize('inventory_change', ['missing-manifest', 'empty', 'illegal', 'duplicate', 'omitted-asset'])
def test_studio_image_retry_exception_rejects_invalid_frontend_inventory(monkeypatch, inventory_change):
    from types import SimpleNamespace
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    original = module.subprocess.check_output
    manifest_command = ['git', 'show', IMAGE_RETRY_HEAD + ':static/app-manifest.json']

    def check_output(args, **kwargs):
        if args != manifest_command:
            return original(args, **kwargs)
        if inventory_change == 'missing-manifest':
            raise subprocess.CalledProcessError(128, args, stderr=b'manifest absent')
        manifest = json.loads(original(args, **kwargs))
        if inventory_change == 'empty':
            manifest['assets'] = []
        elif inventory_change == 'illegal':
            manifest['assets'].append('/static/assets/../server.py')
        elif inventory_change == 'duplicate':
            manifest['assets'].append(manifest['assets'][0])
        else:
            manifest['assets'].pop()
        return json.dumps(manifest).encode('utf-8')

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(
        **{**vars(subprocess), 'check_output': check_output}))
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD)


@pytest.mark.parametrize('path_change', ['added', 'removed', 'duplicate'])
def test_studio_image_retry_exception_rejects_deployment_path_set_drift(monkeypatch, path_change):
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    paths = module.RELEASE_RELATIVE_PATHS
    if path_change == 'removed':
        paths = tuple(path for path in paths if path != 'membership_http.py')
    else:
        paths = (*paths, 'unreviewed_server_module.py' if path_change == 'added' else paths[0])
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', paths)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256',
                        lambda *a, **k: pytest.fail('changed deployment inventory must fail before payload acceptance'))
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD)


@pytest.mark.parametrize('returncode', [1, 128], ids=['non-native-module-drift', 'diff-cannot-be-proven'])
def test_studio_image_retry_exception_covers_deployed_modules_outside_native_payload(monkeypatch, returncode):
    from types import SimpleNamespace
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    non_native_module = 'membership_http.py'
    assert non_native_module in module.RELEASE_RELATIVE_PATHS
    assert non_native_module not in module.NATIVE_RUNTIME_PAYLOAD_FILES
    expected = ['git', 'diff', '--quiet', IMAGE_RETRY_HEAD, IMAGE_RETRY_HEAD,
                '--', *module.RELEASE_RELATIVE_PATHS]
    original = module.subprocess.run
    checked = []

    def run(args, **kwargs):
        if args == expected:
            checked.append(args)
            return subprocess.CompletedProcess(args, returncode, stdout=b'', stderr=b'')
        return original(args, **kwargs)

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(**{**vars(subprocess), 'run': run}))
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD)
    assert len(checked) == 1
    assert non_native_module in checked[0][checked[0].index('--') + 1:]


@pytest.mark.parametrize('changed_paths,accepted', [
    (['tools/deploy_realism_release.py', 'README.md', 'tests/test_realism_deploy_contract.py',
      'docs/review-before.md', 'docs/review-after.md'], True),
    (['sources/image_edit_business.js'], False),
    (['frontend/membership-admin.js'], False),
    (['build_realism_workbench.py'], False),
    (['workbench_task_runtime.py'], False),
    (['tools/deploy_other_release.py'], False),
    (['sources/old-business.js', 'docs/moved-business.js'], False),
    (['docs/old-notes.js', 'sources/new-business.js'], False),
], ids=['review-tests-docs-only', 'business-source', 'frontend-source', 'builder-source',
        'runtime-builder-helper', 'unreviewed-tool', 'rename-out-of-business', 'rename-into-business'])
def test_studio_image_retry_exception_limits_followup_changes_to_review_paths(monkeypatch, changed_paths, accepted):
    from types import SimpleNamespace
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    expected = ['git', 'diff', '--name-only', '-z', '--no-renames',
                IMAGE_RETRY_HEAD, IMAGE_RETRY_HEAD, '--']
    original = module.subprocess.check_output
    checked = []

    def check_output(args, **kwargs):
        if args == expected:
            checked.append(args)
            # --no-renames must expose both the removed and added path. A move
            # into docs or tests must not hide a change to a business source.
            return ''.join(path + '\0' for path in changed_paths).encode('utf-8')
        return original(args, **kwargs)

    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(
        **{**vars(subprocess), 'check_output': check_output}))
    assert module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD) is accepted
    assert len(checked) == 1


def test_studio_image_retry_and_bugfix_exceptions_do_not_accept_each_other(monkeypatch):
    module = load_module()
    use_pre_h3_pose_paths(monkeypatch, module)
    assert not module.reviewed_studio_bugfix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, IMAGE_RETRY_HEAD)
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STUDIO_BUGFIX_HEAD)


RH_H3_POSE_HEAD = 'ea1f88a3f697f88501154de68bc32e10ec5db729'


def test_rh_h3_pose_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_h3_pose_paths(monkeypatch, module)
    assert module.REVIEWED_RH_H3_POSE_COMMIT == RH_H3_POSE_HEAD
    assert module.REVIEWED_RH_H3_POSE_RUNTIME_SHA256 == (
        'cbd77b42e33b1412ef5089a3e7f4f8d37ae19e05481d854ebfef78b352812a75')
    # Frontend bytes are unchanged from the live ca39edc payload.
    assert module.REVIEWED_RH_H3_POSE_FRONTEND_SHA256 == module.REVIEWED_STUDIO_IMAGE_RETRY_FRONTEND_SHA256
    assert 'h3_pose_workflow.py' in module.RELEASE_RELATIVE_PATHS
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_RH_H3_POSE_RELEASE_PATHS_SHA256 == (
        '252dc8cdf65fbb466579e2cf4a7255b268ae95c82cabc4936a8193736ff1bf7b')
    assert module.reviewed_rh_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, RH_H3_POSE_HEAD)
    assert not module.reviewed_rh_h3_pose_patch('unreviewed-canary', RH_H3_POSE_HEAD)


@pytest.mark.parametrize('current', [IMAGE_RETRY_HEAD, STUDIO_BUGFIX_HEAD,
                                     'a9baed33262000089a7bd04a5431c35efb5b1b73',  # live before this release
                                     '100c8bb', 'HEAD', 'A' * 40, None])
def test_rh_h3_pose_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_h3_pose_paths(monkeypatch, module)
    assert not module.reviewed_rh_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


def test_rh_h3_pose_and_image_retry_exceptions_do_not_accept_each_other():
    module = load_module()
    assert not module.reviewed_studio_image_retry_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, RH_H3_POSE_HEAD)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_rh_h3_pose_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_h3_pose_paths(monkeypatch, module)
    assert module.reviewed_rh_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, RH_H3_POSE_HEAD)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_rh_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, RH_H3_POSE_HEAD)


PROMPT_PRESETS_HEAD = '3764ebb2f78489b1a865ddaa17d5e53138d62785'


def test_prompt_presets_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_prompt_presets_paths(monkeypatch, module)
    assert module.REVIEWED_PROMPT_PRESETS_COMMIT == PROMPT_PRESETS_HEAD
    assert module.REVIEWED_PROMPT_PRESETS_RUNTIME_SHA256 == (
        'bf8c9b2918277d51f690ffcc0100d94ce2da2fd3fa488ae2884a9dfe93753921')
    assert module.REVIEWED_PROMPT_PRESETS_FRONTEND_SHA256 == (
        '64fbc40d427d5e31ee946aeb244584b0042b6915d29e5d5525bc8c0b56f5ee78')
    assert set(PROMPT_PRESETS_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_PROMPT_PRESETS_RELEASE_PATHS_SHA256 == (
        '3e021329357e7658197c68054f79d0b7d9796b6dc42826bfab319106919d9017')
    assert module.reviewed_prompt_presets_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, PROMPT_PRESETS_HEAD)
    assert not module.reviewed_prompt_presets_patch('unreviewed-canary', PROMPT_PRESETS_HEAD)


@pytest.mark.parametrize('current', [RH_H3_POSE_HEAD,
                                     'edb34b76c2f54d558629e296fae4b8948c5e7f44',  # live before this release
                                     '3764ebb', 'HEAD', 'A' * 40, None])
def test_prompt_presets_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_prompt_presets_paths(monkeypatch, module)
    assert not module.reviewed_prompt_presets_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


def test_prompt_presets_and_h3_pose_exceptions_do_not_accept_each_other(monkeypatch):
    module = load_module()
    use_prompt_presets_paths(monkeypatch, module)
    assert not module.reviewed_rh_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, PROMPT_PRESETS_HEAD)
    use_h3_pose_paths(monkeypatch, module)
    assert not module.reviewed_prompt_presets_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, RH_H3_POSE_HEAD)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_prompt_presets_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_prompt_presets_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_prompt_presets_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, PROMPT_PRESETS_HEAD)


STOCKING_RENDER_HEAD = '05d07616dad68451ee417e912bb3e23a77d343d1'


def test_stocking_render_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_stocking_render_paths(monkeypatch, module)
    assert module.REVIEWED_STOCKING_RENDER_COMMIT == STOCKING_RENDER_HEAD
    assert module.REVIEWED_STOCKING_RENDER_RUNTIME_SHA256 == (
        '3b5fc5642c71d47fdeaacc1ef66a4150dacf9168b09eac72b2f2fa2c8d4b08ae')
    assert module.REVIEWED_STOCKING_RENDER_FRONTEND_SHA256 == (
        '9cd3a5581ee1fb7647a0d25f767344ffd9eb7589fb2ee91c89266f920d6de4e4')
    assert set(STOCKING_RENDER_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_RENDER_RELEASE_PATHS_SHA256 == (
        'd50512087851a880df152ed370f83253ccee3856322b598e99ec5c3f381593a4')
    assert module.reviewed_stocking_render_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_RENDER_HEAD)
    assert not module.reviewed_stocking_render_patch('unreviewed-canary', STOCKING_RENDER_HEAD)


@pytest.mark.parametrize('current', [PROMPT_PRESETS_HEAD,
                                     '0145837c6ba77662476f8082eca61651c7bfefef',  # live before this release
                                     '3cc1527', 'HEAD', 'A' * 40, None])
def test_stocking_render_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_stocking_render_paths(monkeypatch, module)
    assert not module.reviewed_stocking_render_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


def test_stocking_render_and_prompt_presets_exceptions_do_not_accept_each_other(monkeypatch):
    module = load_module()
    use_stocking_render_paths(monkeypatch, module)
    assert not module.reviewed_prompt_presets_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_RENDER_HEAD)
    use_prompt_presets_paths(monkeypatch, module)
    assert not module.reviewed_stocking_render_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, PROMPT_PRESETS_HEAD)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_render_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_render_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_render_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_RENDER_HEAD)


H3_POSE_V2_HEAD = '4c6acdbacacedf5931dd532cd80a69110b657f9a'


def test_h3_pose_v2_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_H3_POSE_V2_COMMIT == H3_POSE_V2_HEAD
    assert module.REVIEWED_H3_POSE_V2_RUNTIME_SHA256 == (
        'e4e41778f6d5e04e564fd2e726947be6a2dfcaa2685f9a88a715594511caf6ae')
    assert module.REVIEWED_H3_POSE_V2_FRONTEND_SHA256 == (
        '0ed683b623fb39838294fd32a353817108f42aa74d69410d48efffdfba5d26af')
    use_h3_pose_v2_paths(monkeypatch, module)
    assert set(H3_POSE_V2_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_H3_POSE_V2_RELEASE_PATHS_SHA256 == (
        '716b4256d332dcf440d4fd030c9815d62e0875a627397caf27c4c5c188b0d687')
    assert module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, H3_POSE_V2_HEAD)
    assert not module.reviewed_h3_pose_v2_patch('unreviewed-canary', H3_POSE_V2_HEAD)


@pytest.mark.parametrize('current', [STOCKING_RENDER_HEAD,
                                     'f2501d8f' + '0' * 32,
                                     '338b0e0', '4c6acdb', 'HEAD', 'A' * 40, None])
def test_h3_pose_v2_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


def test_h3_pose_v2_exception_rejects_the_live_v6_commit():
    module = load_module()
    live = subprocess.check_output(['git', 'rev-parse', H3_POSE_V2_HEAD + '^'], cwd=module.BASE, text=True).strip()
    assert live != H3_POSE_V2_HEAD
    assert not module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, live)


def test_h3_pose_v2_and_stocking_render_exceptions_do_not_accept_each_other(monkeypatch):
    module = load_module()
    assert not module.reviewed_stocking_render_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, H3_POSE_V2_HEAD)
    use_stocking_render_paths(monkeypatch, module)
    assert not module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_RENDER_HEAD)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_h3_pose_v2_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_h3_pose_v2_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, H3_POSE_V2_HEAD)


def test_h3_pose_v2_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, H3_POSE_V2_HEAD)


STOCKING_SPB_FIX_HEAD = 'dea675f83875b12ed95cc87c95d0e61af02e29f8'


def test_stocking_spb_fix_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_stocking_spb_fix_paths(monkeypatch, module)
    assert module.REVIEWED_STOCKING_SPB_FIX_COMMIT == STOCKING_SPB_FIX_HEAD
    assert module.REVIEWED_STOCKING_SPB_FIX_RUNTIME_SHA256 == (
        '98b2ad7ff7dbf18b6514c3e09a81b2bb9707558715eb08438263e2791dce7385')
    assert module.REVIEWED_STOCKING_SPB_FIX_FRONTEND_SHA256 == (
        '761e79f053aad2b352b2bb50f4d535886f8e3898a7cf5988f3151fcf88fc9727')
    assert set(STOCKING_SPB_FIX_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_SPB_FIX_RELEASE_PATHS_SHA256 == (
        'c976827ff06b7a7e241cb68e94e08812e36fdd943fc2d6aeafd082268936b288')
    assert module.reviewed_stocking_spb_fix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SPB_FIX_HEAD)
    assert not module.reviewed_stocking_spb_fix_patch('unreviewed-canary', STOCKING_SPB_FIX_HEAD)


@pytest.mark.parametrize('current', [H3_POSE_V2_HEAD,
                                     STOCKING_RENDER_HEAD,
                                     '049d6db', 'HEAD', 'A' * 40, None])
def test_stocking_spb_fix_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_stocking_spb_fix_paths(monkeypatch, module)
    assert not module.reviewed_stocking_spb_fix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


def test_stocking_spb_fix_and_h3_pose_v2_exceptions_do_not_accept_each_other(monkeypatch):
    module = load_module()
    assert not module.reviewed_h3_pose_v2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SPB_FIX_HEAD)
    use_h3_pose_v2_paths(monkeypatch, module)
    assert not module.reviewed_stocking_spb_fix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, H3_POSE_V2_HEAD)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_spb_fix_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_spb_fix_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_spb_fix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SPB_FIX_HEAD)


def test_stocking_spb_fix_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    paths = pre_stocking_preview_compare_paths(module)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*paths, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_spb_fix_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SPB_FIX_HEAD)


STOCKING_PREVIEW_COMPARE_HEAD = 'fc96adad7d9d07a2fc96da43655f2f09ad111438'


def test_stocking_preview_compare_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_PREVIEW_COMPARE_COMMIT == STOCKING_PREVIEW_COMPARE_HEAD
    assert module.REVIEWED_STOCKING_PREVIEW_COMPARE_RUNTIME_SHA256 == (
        '93de16d28098eca71206ae3c5eebe706e1d8da02920c4c536c3ea743d441cf0d')
    assert module.REVIEWED_STOCKING_PREVIEW_COMPARE_FRONTEND_SHA256 == (
        '0a1a02b98413c7a1ce798f9a872358f8268b75b3e25a139f2a7e4cb4b6289bee')
    use_stocking_preview_compare_paths(monkeypatch, module)
    assert set(STOCKING_PREVIEW_COMPARE_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_PREVIEW_COMPARE_RELEASE_PATHS_SHA256 == (
        'd5117b894e46ede98f6de75f74a01d756db86fe110fde1475d29639f35855486')
    assert module.reviewed_stocking_preview_compare_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_PREVIEW_COMPARE_HEAD)
    assert not module.reviewed_stocking_preview_compare_patch('unreviewed-canary', STOCKING_PREVIEW_COMPARE_HEAD)


@pytest.mark.parametrize('current', [STOCKING_SPB_FIX_HEAD, 'fc96ada', 'HEAD', 'A' * 40, None])
def test_stocking_preview_compare_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_preview_compare_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_preview_compare_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_preview_compare_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_preview_compare_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_PREVIEW_COMPARE_HEAD)


def test_stocking_preview_compare_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_preview_compare_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_PREVIEW_COMPARE_HEAD)


STOCKING_V7_MASK_HEAD = '925a044ce492b86ab36049c903486dcbe70345b2'


def test_stocking_v7_mask_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_V7_MASK_COMMIT == STOCKING_V7_MASK_HEAD
    assert module.REVIEWED_STOCKING_V7_MASK_RUNTIME_SHA256 == (
        '5c8a53b4659a6895519c4c62785b5ba9de0970d9984a3cda458a138f36338aa9')
    assert module.REVIEWED_STOCKING_V7_MASK_FRONTEND_SHA256 == (
        '2fef236787852ebfd9ca252558e32ccbc7075bec7b7b4db1843b7ae81dc82a84')
    use_stocking_v7_mask_paths(monkeypatch, module)
    assert set(STOCKING_V7_MASK_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_V7_MASK_RELEASE_PATHS_SHA256 == (
        '3ea6e5466416d685139554cf60029f1a2300820c421a38193b21df0191949f01')
    assert module.reviewed_stocking_v7_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_V7_MASK_HEAD)
    assert not module.reviewed_stocking_v7_mask_patch('unreviewed-canary', STOCKING_V7_MASK_HEAD)


@pytest.mark.parametrize('current', [STOCKING_PREVIEW_COMPARE_HEAD, STOCKING_SPB_FIX_HEAD, '925a044', 'HEAD', 'A' * 40, None])
def test_stocking_v7_mask_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_v7_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_v7_mask_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_v7_mask_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_v7_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_V7_MASK_HEAD)


def test_stocking_v7_mask_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_v7_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_V7_MASK_HEAD)


SPEED_UX_BATCH1_HEAD = '7220a8e636c985688ad6ed1f5dccaa08d74d6be8'


def test_speed_ux_batch1_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_SPEED_UX_BATCH1_COMMIT == SPEED_UX_BATCH1_HEAD
    assert module.REVIEWED_SPEED_UX_BATCH1_RUNTIME_SHA256 == (
        '8124c49c5635bf44964922efcd04e9d09c9700d9f9325e210cb02bd1b9760018')
    assert module.REVIEWED_SPEED_UX_BATCH1_FRONTEND_SHA256 == (
        'a8a103d4524d3b4e68d33afdd173b015c3c2eced3c4fc66a50e98864fd36ebcf')
    use_speed_ux_batch1_paths(monkeypatch, module)
    assert set(SPEED_UX_BATCH1_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_SPEED_UX_BATCH1_RELEASE_PATHS_SHA256 == (
        'a6820efc9db50cd02c9b407dddcfa27eb56e4a1b33e3bbd1bf19b38eb471ff12')
    assert module.reviewed_speed_ux_batch1_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, SPEED_UX_BATCH1_HEAD)
    assert not module.reviewed_speed_ux_batch1_patch('unreviewed-canary', SPEED_UX_BATCH1_HEAD)


@pytest.mark.parametrize('current', [STOCKING_V7_MASK_HEAD, STOCKING_PREVIEW_COMPARE_HEAD, '7220a8e', 'HEAD', 'A' * 40, None])
def test_speed_ux_batch1_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_speed_ux_batch1_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_speed_ux_batch1_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_speed_ux_batch1_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_speed_ux_batch1_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, SPEED_UX_BATCH1_HEAD)


def test_speed_ux_batch1_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_speed_ux_batch1_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, SPEED_UX_BATCH1_HEAD)


STOCKING_QWEN21_BATCH2_HEAD = '409b85c955458b51a12ca169ba185f5f8d055611'


def test_stocking_qwen21_batch2_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_QWEN21_BATCH2_COMMIT == STOCKING_QWEN21_BATCH2_HEAD
    assert module.REVIEWED_STOCKING_QWEN21_BATCH2_RUNTIME_SHA256 == (
        'e0b4fc351b1de9befb3d89075502147201fcc2d293f3834ef79f709580fde0f5')
    assert module.REVIEWED_STOCKING_QWEN21_BATCH2_FRONTEND_SHA256 == (
        'e88ae19b5d17bfd318595621cfb0cfb98a43111276bdf7cefcca9d02560e045a')
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    assert set(STOCKING_QWEN21_BATCH2_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_QWEN21_BATCH2_RELEASE_PATHS_SHA256 == (
        '5f08f24d26656db2f506350ff493e0d44cf6f718ded77723e30fbcf0582de9b5')
    assert module.reviewed_stocking_qwen21_batch2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_QWEN21_BATCH2_HEAD)
    assert not module.reviewed_stocking_qwen21_batch2_patch('unreviewed-canary', STOCKING_QWEN21_BATCH2_HEAD)


@pytest.mark.parametrize('current', [SPEED_UX_BATCH1_HEAD, STOCKING_V7_MASK_HEAD, '409b85c', 'HEAD', 'A' * 40, None])
def test_stocking_qwen21_batch2_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_qwen21_batch2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_qwen21_batch2_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_qwen21_batch2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_QWEN21_BATCH2_HEAD)


def test_stocking_qwen21_batch2_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_qwen21_batch2_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_QWEN21_BATCH2_HEAD)


STOCKING_QWEN21_SAM_MASK_HEAD = '7f59c54ed72852f0d686fe1ff245c015decad8ea'


def test_stocking_qwen21_sam_mask_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_QWEN21_SAM_MASK_COMMIT == STOCKING_QWEN21_SAM_MASK_HEAD
    assert module.REVIEWED_STOCKING_QWEN21_SAM_MASK_RUNTIME_SHA256 == (
        'e0b4fc351b1de9befb3d89075502147201fcc2d293f3834ef79f709580fde0f5')
    assert module.REVIEWED_STOCKING_QWEN21_SAM_MASK_FRONTEND_SHA256 == (
        'e88ae19b5d17bfd318595621cfb0cfb98a43111276bdf7cefcca9d02560e045a')
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_QWEN21_SAM_MASK_RELEASE_PATHS_SHA256 == (
        '5f08f24d26656db2f506350ff493e0d44cf6f718ded77723e30fbcf0582de9b5')
    assert module.reviewed_stocking_qwen21_sam_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_QWEN21_SAM_MASK_HEAD)
    assert not module.reviewed_stocking_qwen21_sam_mask_patch('unreviewed-canary', STOCKING_QWEN21_SAM_MASK_HEAD)


@pytest.mark.parametrize('current', [STOCKING_QWEN21_BATCH2_HEAD, SPEED_UX_BATCH1_HEAD, '7f59c54', 'HEAD', 'A' * 40, None])
def test_stocking_qwen21_sam_mask_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_qwen21_sam_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_qwen21_sam_mask_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_qwen21_sam_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_QWEN21_SAM_MASK_HEAD)


def test_stocking_qwen21_sam_mask_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_qwen21_sam_mask_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_QWEN21_SAM_MASK_HEAD)


STOCKING_SEGFORMER_V82_HEAD = '1c6cb4d763b10bb2ca40082140b06529e6c8e9d9'


def test_stocking_segformer_v82_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_SEGFORMER_V82_COMMIT == STOCKING_SEGFORMER_V82_HEAD
    assert module.REVIEWED_STOCKING_SEGFORMER_V82_RUNTIME_SHA256 == (
        'e0b4fc351b1de9befb3d89075502147201fcc2d293f3834ef79f709580fde0f5')
    assert module.REVIEWED_STOCKING_SEGFORMER_V82_FRONTEND_SHA256 == (
        'e88ae19b5d17bfd318595621cfb0cfb98a43111276bdf7cefcca9d02560e045a')
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_SEGFORMER_V82_RELEASE_PATHS_SHA256 == (
        '5f08f24d26656db2f506350ff493e0d44cf6f718ded77723e30fbcf0582de9b5')
    assert module.reviewed_stocking_segformer_v82_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SEGFORMER_V82_HEAD)
    assert not module.reviewed_stocking_segformer_v82_patch('unreviewed-canary', STOCKING_SEGFORMER_V82_HEAD)


@pytest.mark.parametrize('current', [STOCKING_QWEN21_SAM_MASK_HEAD, STOCKING_QWEN21_BATCH2_HEAD, '1c6cb4d', 'HEAD', 'A' * 40, None])
def test_stocking_segformer_v82_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_segformer_v82_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_segformer_v82_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_segformer_v82_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SEGFORMER_V82_HEAD)


def test_stocking_segformer_v82_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_segformer_v82_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SEGFORMER_V82_HEAD)


STOCKING_SEGFORMER_V83_HEAD = '61d7aafd19b0e8faa8ba16faa23d1b4d5915e1b9'


def test_stocking_segformer_v83_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_SEGFORMER_V83_COMMIT == STOCKING_SEGFORMER_V83_HEAD
    assert module.REVIEWED_STOCKING_SEGFORMER_V83_RUNTIME_SHA256 == (
        'e0b4fc351b1de9befb3d89075502147201fcc2d293f3834ef79f709580fde0f5')
    assert module.REVIEWED_STOCKING_SEGFORMER_V83_FRONTEND_SHA256 == (
        'e88ae19b5d17bfd318595621cfb0cfb98a43111276bdf7cefcca9d02560e045a')
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_SEGFORMER_V83_RELEASE_PATHS_SHA256 == (
        '5f08f24d26656db2f506350ff493e0d44cf6f718ded77723e30fbcf0582de9b5')
    assert module.reviewed_stocking_segformer_v83_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SEGFORMER_V83_HEAD)
    assert not module.reviewed_stocking_segformer_v83_patch('unreviewed-canary', STOCKING_SEGFORMER_V83_HEAD)


@pytest.mark.parametrize('current', [STOCKING_SEGFORMER_V82_HEAD, STOCKING_QWEN21_SAM_MASK_HEAD, '61d7aaf', 'HEAD', 'A' * 40, None])
def test_stocking_segformer_v83_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_segformer_v83_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_segformer_v83_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_qwen21_batch2_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_segformer_v83_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SEGFORMER_V83_HEAD)


def test_stocking_segformer_v83_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_segformer_v83_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_SEGFORMER_V83_HEAD)


STOCKING_INLINE_CARD_HEAD = '7684b43e3a9981001994eda7a093c84126cd0d18'


def test_stocking_inline_card_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_STOCKING_INLINE_CARD_COMMIT == STOCKING_INLINE_CARD_HEAD
    assert module.REVIEWED_STOCKING_INLINE_CARD_RUNTIME_SHA256 == (
        'fb678aa399628f2fcd8e4d4bfa23e7468f4d1651b2e830929a31cfaf79268f8b')
    assert module.REVIEWED_STOCKING_INLINE_CARD_FRONTEND_SHA256 == (
        '1d8f761190233324c90935847beb969848f7c8bb1b0eeb06542c229d9439d9e8')
    use_stocking_inline_card_paths(monkeypatch, module)
    assert set(STOCKING_INLINE_CARD_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_STOCKING_INLINE_CARD_RELEASE_PATHS_SHA256 == (
        '9e1a14ec46281ac4c6d644d57892e203280359d5d05ccca41ed89db2da1d9ad6')
    assert module.reviewed_stocking_inline_card_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_INLINE_CARD_HEAD)
    assert not module.reviewed_stocking_inline_card_patch('unreviewed-canary', STOCKING_INLINE_CARD_HEAD)


@pytest.mark.parametrize('current', [STOCKING_SEGFORMER_V83_HEAD, STOCKING_SEGFORMER_V82_HEAD, '7684b43', 'HEAD', 'A' * 40, None])
def test_stocking_inline_card_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_stocking_inline_card_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_stocking_inline_card_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_stocking_inline_card_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_stocking_inline_card_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_INLINE_CARD_HEAD)


def test_stocking_inline_card_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_stocking_inline_card_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, STOCKING_INLINE_CARD_HEAD)


CREATOR_QUEUE_BATCH3_HEAD = '73220fb8a95d26f447a00bdf1614605573040619'


def test_creator_queue_batch3_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    assert module.REVIEWED_CREATOR_QUEUE_BATCH3_COMMIT == CREATOR_QUEUE_BATCH3_HEAD
    assert module.REVIEWED_CREATOR_QUEUE_BATCH3_RUNTIME_SHA256 == (
        '3dfa746bef14aeee298ad14e4eafad0f149d90e080d6295fdd0d09f196783b6d')
    assert module.REVIEWED_CREATOR_QUEUE_BATCH3_FRONTEND_SHA256 == (
        'be67c528655ad36846618c2e96ba893c7335d791c2bf75d9a33f16ed72782b45')
    use_creator_queue_batch3_paths(monkeypatch, module)
    assert set(CREATOR_QUEUE_BATCH3_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_CREATOR_QUEUE_BATCH3_RELEASE_PATHS_SHA256 == (
        '20327dfd5c7a1200d1f5860ae359b6b8d9189f6e4475de76483b5635845a732e')
    assert module.reviewed_creator_queue_batch3_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_QUEUE_BATCH3_HEAD)
    assert not module.reviewed_creator_queue_batch3_patch('unreviewed-canary', CREATOR_QUEUE_BATCH3_HEAD)


@pytest.mark.parametrize('current', [STOCKING_INLINE_CARD_HEAD, STOCKING_SEGFORMER_V83_HEAD, '73220fb', 'HEAD', 'A' * 40, None])
def test_creator_queue_batch3_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_creator_queue_batch3_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_creator_queue_batch3_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_creator_queue_batch3_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_creator_queue_batch3_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_QUEUE_BATCH3_HEAD)


def test_creator_queue_batch3_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_creator_queue_batch3_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_QUEUE_BATCH3_HEAD)


CREATOR_24H_PREVIEW_RESILIENCE_HEAD = 'df90013036014a42963f41d58ce2c4ff2286399c'


def test_creator_24h_preview_resilience_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_creator_24h_preview_resilience_paths(monkeypatch, module)
    assert module.REVIEWED_CREATOR_24H_PREVIEW_RESILIENCE_COMMIT == CREATOR_24H_PREVIEW_RESILIENCE_HEAD
    assert module.REVIEWED_CREATOR_24H_PREVIEW_RESILIENCE_RUNTIME_SHA256 == (
        'a363036d566a6dffa327ba050c62f00049f73a468acf72a9e46525a34fc41344')
    assert module.REVIEWED_CREATOR_24H_PREVIEW_RESILIENCE_FRONTEND_SHA256 == (
        '4f921d614ee2fc3960e2f303de127383c3c8c7ec4d52a5f2e2a15d47609b8318')
    assert set(CREATOR_24H_PREVIEW_RESILIENCE_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_CREATOR_24H_PREVIEW_RESILIENCE_RELEASE_PATHS_SHA256 == (
        'c98d10f75e413475b4ccc93ee44895bd9404078212b919c4473614c42512c3c6')
    assert module.reviewed_creator_24h_preview_resilience_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_24H_PREVIEW_RESILIENCE_HEAD)
    assert not module.reviewed_creator_24h_preview_resilience_patch('unreviewed-canary', CREATOR_24H_PREVIEW_RESILIENCE_HEAD)


@pytest.mark.parametrize('current', [CREATOR_QUEUE_BATCH3_HEAD, STOCKING_INLINE_CARD_HEAD, 'f06af76', 'df90013', 'HEAD', 'A' * 40, None])
def test_creator_24h_preview_resilience_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_creator_24h_preview_resilience_paths(monkeypatch, module)
    assert not module.reviewed_creator_24h_preview_resilience_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_creator_24h_preview_resilience_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_creator_24h_preview_resilience_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_creator_24h_preview_resilience_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_24H_PREVIEW_RESILIENCE_HEAD)


def test_creator_24h_preview_resilience_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    use_creator_24h_preview_resilience_paths(monkeypatch, module)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_creator_24h_preview_resilience_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_24H_PREVIEW_RESILIENCE_HEAD)


GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD = 'b515bc6d47600480a05c8649762865b62e57e3dc'


def test_gpu_instance_and_original_styles_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_gpu_instance_and_original_styles_paths(monkeypatch, module)
    assert module.REVIEWED_GPU_INSTANCE_AND_ORIGINAL_STYLES_COMMIT == GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD
    assert module.REVIEWED_GPU_INSTANCE_AND_ORIGINAL_STYLES_RUNTIME_SHA256 == (
        'a577cd73c87823ac25bac9bade0520d1dccfa3587e836af57d435b37307ce368')
    assert module.REVIEWED_GPU_INSTANCE_AND_ORIGINAL_STYLES_FRONTEND_SHA256 == (
        '44b574cb82bc055bf7329dbd12c318c65b975b9681eee0f698dab409dedab7fc')
    assert set(GPU_INSTANCE_AND_ORIGINAL_STYLES_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_GPU_INSTANCE_AND_ORIGINAL_STYLES_RELEASE_PATHS_SHA256 == (
        'a4c42b38718ad8709e4e44675249e03948ef32c9568a0f7562319cb45008fa3b')
    assert module.reviewed_gpu_instance_and_original_styles_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD)
    assert not module.reviewed_gpu_instance_and_original_styles_patch('unreviewed-canary', GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD)


@pytest.mark.parametrize('current', [CREATOR_24H_PREVIEW_RESILIENCE_HEAD, CREATOR_QUEUE_BATCH3_HEAD, 'b515bc6', 'HEAD', 'A' * 40, None])
def test_gpu_instance_and_original_styles_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_gpu_instance_and_original_styles_paths(monkeypatch, module)
    assert not module.reviewed_gpu_instance_and_original_styles_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_gpu_instance_and_original_styles_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_gpu_instance_and_original_styles_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_gpu_instance_and_original_styles_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD)


def test_gpu_instance_and_original_styles_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    use_gpu_instance_and_original_styles_paths(monkeypatch, module)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_gpu_instance_and_original_styles_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD)


GPU_VIDEO_H3_POSE_HEAD = '9167c01e5f1ea3ad9f9dc4f3de30cf4614607605'


def test_gpu_video_h3_pose_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_gpu_video_h3_pose_paths(monkeypatch, module)
    assert module.REVIEWED_GPU_VIDEO_H3_POSE_COMMIT == GPU_VIDEO_H3_POSE_HEAD
    assert module.REVIEWED_GPU_VIDEO_H3_POSE_RUNTIME_SHA256 == (
        '6885c872f7f4f3c800bdf431b017249a804bf409f248992ff2559db7ca59f706')
    assert module.REVIEWED_GPU_VIDEO_H3_POSE_FRONTEND_SHA256 == (
        'c2c4fdcbfb9b6f1441f84c0ffd05fb36c3156c79e5db9ece76ed8721e8fe6536')
    assert set(GPU_VIDEO_H3_POSE_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_GPU_VIDEO_H3_POSE_RELEASE_PATHS_SHA256 == (
        '67088a7b65c93fa4dbd19ad9fc7b7b791245a7ffc782b306c37e1a8f686cb2d2')
    assert module.reviewed_gpu_video_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_VIDEO_H3_POSE_HEAD)
    assert not module.reviewed_gpu_video_h3_pose_patch('unreviewed-canary', GPU_VIDEO_H3_POSE_HEAD)


@pytest.mark.parametrize('current', [GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD, CREATOR_24H_PREVIEW_RESILIENCE_HEAD, 'f2cfbd4', 'HEAD', 'A' * 40, None])
def test_gpu_video_h3_pose_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_gpu_video_h3_pose_paths(monkeypatch, module)
    assert not module.reviewed_gpu_video_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_gpu_video_h3_pose_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_gpu_video_h3_pose_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_gpu_video_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_VIDEO_H3_POSE_HEAD)


def test_gpu_video_h3_pose_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    use_gpu_video_h3_pose_paths(monkeypatch, module)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_gpu_video_h3_pose_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_VIDEO_H3_POSE_HEAD)


SKETCH_REPRO_STYLE_HEAD = 'c690fec5d76c5c2d2a9b4776814e46efbd05e244'


def test_sketch_repro_style_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_sketch_repro_style_paths(monkeypatch, module)
    assert module.REVIEWED_SKETCH_REPRO_STYLE_COMMIT == SKETCH_REPRO_STYLE_HEAD
    assert module.REVIEWED_SKETCH_REPRO_STYLE_RUNTIME_SHA256 == (
        '7ed4c09c83fa1d78a64ce34771f7bc8b059792ffab88d63973ce1eab1d7f7720')
    assert module.REVIEWED_SKETCH_REPRO_STYLE_FRONTEND_SHA256 == (
        '76b0cffed5f882cbcedeca77fb1b063005f95680bad888019bd77007a8604231')
    assert set(SKETCH_REPRO_STYLE_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_SKETCH_REPRO_STYLE_RELEASE_PATHS_SHA256 == (
        'cecaa3d1e20521fa5cb3dbc170173af667a1f46a3992aeee06f056561cf51321')
    assert module.reviewed_sketch_repro_style_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, SKETCH_REPRO_STYLE_HEAD)
    assert not module.reviewed_sketch_repro_style_patch('unreviewed-canary', SKETCH_REPRO_STYLE_HEAD)


@pytest.mark.parametrize('current', [GPU_VIDEO_H3_POSE_HEAD, GPU_INSTANCE_AND_ORIGINAL_STYLES_HEAD, 'c690fec', 'HEAD', 'A' * 40, None])
def test_sketch_repro_style_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_sketch_repro_style_paths(monkeypatch, module)
    assert not module.reviewed_sketch_repro_style_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_sketch_repro_style_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_sketch_repro_style_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_sketch_repro_style_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, SKETCH_REPRO_STYLE_HEAD)


def test_sketch_repro_style_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    use_sketch_repro_style_paths(monkeypatch, module)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_sketch_repro_style_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, SKETCH_REPRO_STYLE_HEAD)


CREATOR_NONE_OPTION_HEAD = '0a6268600aab8c88b84bdabb7b2f462346686052'


def test_creator_none_option_exception_accepts_the_exact_reviewed_payload(monkeypatch):
    module = load_module()
    use_creator_none_option_paths(monkeypatch, module)
    assert module.REVIEWED_CREATOR_NONE_OPTION_COMMIT == CREATOR_NONE_OPTION_HEAD
    assert module.REVIEWED_CREATOR_NONE_OPTION_RUNTIME_SHA256 == (
        'b5785967885edeaf50a1564f019df081cbc8643313035bb01fa1226f879bfe75')
    assert module.REVIEWED_CREATOR_NONE_OPTION_FRONTEND_SHA256 == (
        '0c433117bd1787bdacb5a063d6e107698e3443b349d53b7d0e60c34b8a7d6a1c')
    assert set(CREATOR_NONE_OPTION_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_CREATOR_NONE_OPTION_RELEASE_PATHS_SHA256 == (
        '09a6307cf794b0874c86e25ee4df1c94ca802f29615a31b7947a3550a3abe138')
    assert module.reviewed_creator_none_option_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_NONE_OPTION_HEAD)
    assert not module.reviewed_creator_none_option_patch('unreviewed-canary', CREATOR_NONE_OPTION_HEAD)


@pytest.mark.parametrize('current', [SKETCH_REPRO_STYLE_HEAD, GPU_VIDEO_H3_POSE_HEAD, '0a62686', 'HEAD', 'A' * 40, None])
def test_creator_none_option_exception_rejects_other_commits(monkeypatch, current):
    module = load_module()
    use_creator_none_option_paths(monkeypatch, module)
    assert not module.reviewed_creator_none_option_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_creator_none_option_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    use_creator_none_option_paths(monkeypatch, module)
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_creator_none_option_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_NONE_OPTION_HEAD)


def test_creator_none_option_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    use_creator_none_option_paths(monkeypatch, module)
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_creator_none_option_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, CREATOR_NONE_OPTION_HEAD)


GPU_QUEUE_STATUS_QWEN21_HEAD = 'd2af6170052027fd78bbc30da46159543ce3f4a5'


def test_gpu_queue_status_qwen21_exception_accepts_the_exact_reviewed_payload():
    module = load_module()
    assert module.REVIEWED_GPU_QUEUE_STATUS_QWEN21_COMMIT == GPU_QUEUE_STATUS_QWEN21_HEAD
    assert module.REVIEWED_GPU_QUEUE_STATUS_QWEN21_RUNTIME_SHA256 == (
        'd811d5f31564982129ca3128b545409a9e3bdd6d711653ffbd5670cdd78fd501')
    assert module.REVIEWED_GPU_QUEUE_STATUS_QWEN21_FRONTEND_SHA256 == (
        '735aa68b8cd50f0d56aef20c864a1e75f89f2cb3585a22ce966b6ab2d6f25d4a')
    assert set(GPU_QUEUE_STATUS_QWEN21_ASSET_RENAMES) <= set(module.RELEASE_RELATIVE_PATHS)
    paths_digest = hashlib.sha256(('\n'.join(sorted(module.RELEASE_RELATIVE_PATHS)) + '\n').encode()).hexdigest()
    assert paths_digest == module.REVIEWED_GPU_QUEUE_STATUS_QWEN21_RELEASE_PATHS_SHA256 == (
        'aed8922a4975ac94db039e4fa384da7456f9c47dc962e3e491e62ddd92fcbbd7')
    assert module.reviewed_gpu_queue_status_qwen21_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_QUEUE_STATUS_QWEN21_HEAD)
    assert not module.reviewed_gpu_queue_status_qwen21_patch('unreviewed-canary', GPU_QUEUE_STATUS_QWEN21_HEAD)


@pytest.mark.parametrize('current', [CREATOR_NONE_OPTION_HEAD, SKETCH_REPRO_STYLE_HEAD, 'd2af617', 'HEAD', 'A' * 40, None])
def test_gpu_queue_status_qwen21_exception_rejects_other_commits(current):
    module = load_module()
    assert not module.reviewed_gpu_queue_status_qwen21_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, current)


@pytest.mark.parametrize('changed_payload', ['runtime', 'frontend'])
def test_gpu_queue_status_qwen21_exception_rejects_payload_drift(monkeypatch, changed_payload):
    module = load_module()
    original = module.git_runtime_payload_sha256

    def digest(commit, **kwargs):
        is_runtime = kwargs.get('files') == module.NATIVE_RUNTIME_PAYLOAD_FILES
        if is_runtime == (changed_payload == 'runtime'):
            return '0' * 64
        return original(commit, **kwargs)
    monkeypatch.setattr(module, 'git_runtime_payload_sha256', digest)
    assert not module.reviewed_gpu_queue_status_qwen21_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_QUEUE_STATUS_QWEN21_HEAD)


def test_gpu_queue_status_qwen21_exception_rejects_a_changed_release_path_set(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, 'RELEASE_RELATIVE_PATHS', (*module.RELEASE_RELATIVE_PATHS, 'static/assets/extra.js'))
    assert not module.reviewed_gpu_queue_status_qwen21_patch(module.REVIEWED_AV1_UPLOAD_TESTED_COMMIT, GPU_QUEUE_STATUS_QWEN21_HEAD)

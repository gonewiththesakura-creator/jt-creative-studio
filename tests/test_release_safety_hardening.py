import hashlib
import importlib.util
import gzip
import os
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import threading
import time
import types

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "deploy_realism_release.py"


def load_module():
    spec = importlib.util.spec_from_file_location("deploy_release_safety", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_gate_rejects_an_empty_test_directory(tmp_path):
    module = load_module()

    with pytest.raises(RuntimeError, match="no release tests discovered"):
        module.run_release_tests(tmp_path)


@pytest.mark.parametrize(
    "name,source,missing",
    [
        ("test_only_pytest.py", "def test_only():\n    assert True\n", "script contracts"),
        ("test_only_script.py", "raise SystemExit(0)\n", "pytest files"),
    ],
)
def test_release_gate_rejects_an_empty_lane(tmp_path, name, source, missing):
    module = load_module()
    (tmp_path / name).write_text(source, encoding="utf-8")

    with pytest.raises(RuntimeError, match=missing):
        module.run_release_tests(tmp_path)


def test_default_release_gate_locks_the_reviewed_lane_baselines(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, "classify_release_tests", lambda test_dir=None: (
        [Path(f"script-{index}.py") for index in range(module.MIN_SCRIPT_CONTRACTS - 1)],
        [Path(f"pytest-{index}.py") for index in range(module.MIN_PYTEST_FILES)],
    ))
    with pytest.raises(RuntimeError, match="inventory shrank"):
        module.run_release_tests()


def test_default_release_gate_rejects_an_equal_size_inventory_substitution(monkeypatch):
    module = load_module()
    scripts, pytest_files = module.classify_release_tests()
    scripts = [*scripts[:-1], scripts[-1].with_name("test_substitute_contract.py")]
    monkeypatch.setattr(module, "classify_release_tests", lambda test_dir=None: (
        scripts, pytest_files,
    ))
    with pytest.raises(RuntimeError, match="inventory differs"):
        module.run_release_tests()


def test_release_source_identity_rejects_a_head_change_after_tests(monkeypatch):
    module = load_module()
    heads = iter(["a" * 40, "b" * 40])

    class Result:
        def __init__(self, stdout):
            self.stdout = stdout

    def fake_run(command, **kwargs):
        if command[1:] == ["status", "--porcelain"]:
            return Result("")
        if command[1:] == ["rev-parse", "HEAD"]:
            return Result(next(heads) + "\n")
        raise AssertionError(command)

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    reviewed_head = module.require_clean_git()
    with pytest.raises(RuntimeError, match="HEAD changed while release tests were running"):
        module.require_clean_git(expected_head=reviewed_head)


def test_main_rechecks_the_same_clean_head_after_the_test_gate():
    source = SCRIPT.read_text(encoding="utf-8")
    main = source.split("def main(", 1)[1]

    first = main.index("reviewed_head = require_clean_git()")
    tests = main.index("run_release_tests()", first)
    second = main.index("require_clean_git(expected_head=reviewed_head)", tests)
    files = main.index("files = release_files()", second)
    snapshot = main.index("release_payloads_from_head(files, reviewed_head)", files)
    deploy = main.index("deploy(\n        files, payloads", snapshot)
    assert first < tests < second < files < snapshot < deploy


def test_release_payloads_come_from_the_reviewed_commit(monkeypatch):
    module = load_module()
    local = module.BASE / "server.py"

    class Result:
        returncode = 0
        stdout = b"committed bytes"
        stderr = b""

    calls = []
    monkeypatch.setattr(module.subprocess, "run", lambda command, **kwargs:
                        calls.append(command) or Result())
    payloads = module.release_payloads_from_head(
        {local: module.REMOTE_ROOT + "/server.py"}, "a" * 40,
    )
    assert payloads == {local: b"committed bytes"}
    assert calls == [["git", "show", "a" * 40 + ":server.py"]]


def test_deploy_never_rereads_mutable_worktree_bytes():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert ".read_bytes()" not in deploy
    assert "payloads[local]" in deploy


@pytest.mark.parametrize("busy_key", ["cloud_busy", "local_busy", "api_busy"])
def test_public_idle_gate_rejects_each_active_backend(monkeypatch, busy_key):
    module = load_module()
    health = {
        "ok": True,
        "cloud_busy": False,
        "local_busy": False,
        "api_busy": False,
    }
    health[busy_key] = True
    monkeypatch.setattr(module, "fetch_json", lambda base, path: health)

    with pytest.raises(RuntimeError, match=busy_key):
        module.require_public_idle("http://panel", phase="pre-stop")


def test_public_idle_gate_fails_closed_when_busy_fields_are_missing(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, "fetch_json", lambda base, path: {"ok": True})

    with pytest.raises(RuntimeError, match="invalid health response"):
        module.require_public_idle("http://panel", phase="preflight")


def test_public_idle_gate_does_not_require_the_local_comfy_tunnel(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, "fetch_json", lambda base, path: {
        "ok": False, "local_comfy_ok": False,
        "cloud_busy": False, "local_busy": False, "api_busy": False,
    })
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)

    health = module.require_public_idle("http://panel", phase="preflight")
    assert health["ok"] is False


def test_public_idle_gate_requires_a_stable_idle_window(monkeypatch):
    module = load_module()
    samples = []
    sleeps = []
    monkeypatch.setattr(module, "fetch_json", lambda base, path: samples.append(path) or {
        "ok": True, "cloud_busy": False, "local_busy": False, "api_busy": False,
    })
    monkeypatch.setattr(module.time, "sleep", lambda seconds: sleeps.append(seconds))

    result = module.require_public_idle("http://panel", phase="preflight")
    assert result["ok"] is True
    assert samples == ["/api/health"] * module.IDLE_STABILITY_CHECKS
    assert sleeps == [module.IDLE_STABILITY_INTERVAL] * (module.IDLE_STABILITY_CHECKS - 1)


IDLE_DRAINED = {"draining": True, "cloud_busy": False, "local_busy": False, "api_busy": False}


@pytest.mark.parametrize("busy_key", ["cloud_busy", "local_busy", "api_busy"])
def test_drained_idle_gate_rejects_each_active_backend(monkeypatch, busy_key):
    module = load_module()
    calls = []

    def drain(client, enabled):
        calls.append(enabled)
        return dict(IDLE_DRAINED, **{busy_key: True})

    monkeypatch.setattr(module, "set_remote_release_drain", drain)
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    with pytest.raises(module.ReleaseBusyError, match=busy_key):
        module.require_drained_idle(object(), phase="drained-pre-stop")
    assert calls == [True]


def test_drained_idle_gate_requires_a_stable_window_and_never_reopens(monkeypatch):
    module = load_module()
    calls, sleeps = [], []
    monkeypatch.setattr(module, "set_remote_release_drain",
                        lambda client, enabled: calls.append(enabled) or dict(IDLE_DRAINED))
    monkeypatch.setattr(module.time, "sleep", sleeps.append)
    assert module.require_drained_idle(object(), phase="drained-pre-stop") == IDLE_DRAINED
    assert calls == [True] * module.IDLE_STABILITY_CHECKS
    assert sleeps == [module.IDLE_STABILITY_INTERVAL] * (module.IDLE_STABILITY_CHECKS - 1)


def test_drained_idle_gate_catches_work_admitted_just_before_draining(monkeypatch):
    module = load_module()
    samples = iter([dict(IDLE_DRAINED), dict(IDLE_DRAINED, cloud_busy=True)])
    monkeypatch.setattr(module, "set_remote_release_drain", lambda client, enabled: next(samples))
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    with pytest.raises(module.ReleaseBusyError, match="drained-pre-stop: .*cloud_busy"):
        module.require_drained_idle(object(), phase="drained-pre-stop")
    with pytest.raises(ValueError):
        module.require_drained_idle(object(), phase="x", samples=0)


def test_public_health_idle_is_consulted_only_by_the_legacy_bootstrap():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    lines = deploy.splitlines()
    calls = [index for index, line in enumerate(lines) if "require_public_idle(" in line]
    assert len(calls) == 2
    for index in calls:
        previous = next(line for line in reversed(lines[:index])
                        if line.strip() and not line.strip().startswith("#"))
        assert previous.strip() == "if bootstrap_drain_contract:"
        assert len(previous) - len(previous.lstrip()) < len(lines[index]) - len(lines[index].lstrip())


def test_deploy_samples_drained_idle_before_isolation_and_stop():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]

    metadata_read = deploy.index('creds_path.read_text(encoding="utf-8")')
    key_read = deploy.index("paramiko.Ed25519Key.from_private_key_file(", metadata_read)
    connect = deploy.index("client.connect(", key_read)
    keepalive = deploy.index("configure_ssh_transport(client)", connect)
    acquire = deploy.index("acquire_release_lock(client, transaction)", keepalive)
    prepared = deploy.index('write_transaction_phase(client, transaction, "prepared")', acquire)
    start_mark = deploy.index("start_draining_set = True", prepared)
    start_drain = deploy.index("set_release_start_draining(client, True)", start_mark)
    drain_mark = deploy.index("drain_enabled = True", start_drain)
    drain = deploy.index("enable_remote_release_drain(client)", drain_mark)
    drained_idle = deploy.index('require_drained_idle(client, phase="drained-pre-stop")', drain)
    isolated_mark = deploy.index("watchdog_isolated = True", drained_idle)
    isolate = deploy.index("isolate_watchdog(client)", isolated_mark)
    stop = deploy.index('command(client, "sudo systemctl stop comfy-panel"', isolate)
    assert metadata_read < key_read < connect < keepalive < acquire < prepared
    assert prepared < start_mark < start_drain < drain_mark < drain < drained_idle
    assert drained_idle < isolated_mark < isolate < stop


def test_post_start_checks_use_server_state_and_public_bytes_before_commit():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    start = deploy.index('command(client, "sudo systemctl start comfy-panel"')
    drained = deploy.index("drained = wait_for_remote_release_drain(client)", start)
    live = deploy.index("live = wait_for_live(public_base, timeout=60)", drained)
    runtime = deploy.index(
        "require_dreamapi_release_runtime(remote_dreamapi_runtime(client), drained)", live)
    names = deploy.index('require_release_workflow_names(payloads[BASE / "config.json"])', runtime)
    shell = deploy.index("verify_public_app_shell_release(public_base, payloads)", names)
    boundary = deploy.index("verify_public_membership_boundary(public_base)", shell)
    watchdog = deploy.index("install_watchdog_units(client)", boundary)
    commit = deploy.index('write_transaction_phase(client, transaction, "committed")', watchdog)
    assert start < drained < live < runtime < names < shell < boundary < watchdog < commit
    # Nothing in the release reads a login-gated API anonymously any more.
    assert "fetch_json(public_base" not in deploy


def test_release_authenticates_with_the_ignored_ed25519_key_not_a_password():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    ignore_patterns = {
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    assert 'DEPLOY_SSH_KEY_PATH = BASE / "tools" / "id_ed25519"' in source
    assert "paramiko.Ed25519Key.from_private_key_file(" in deploy
    assert "pkey=deploy_key" in deploy
    assert "password=" not in deploy
    assert 'creds["password"]' not in deploy
    assert "tools/id_ed25519" in ignore_patterns


def test_ssh_transport_keepalive_requires_an_active_authenticated_transport():
    module = load_module()
    intervals = []

    class Transport:
        def __init__(self, active):
            self.active = active

        def is_active(self):
            return self.active

        def set_keepalive(self, interval):
            intervals.append(interval)

    active = Transport(True)
    assert module.configure_ssh_transport(
        types.SimpleNamespace(get_transport=lambda: active)
    ) is active
    assert intervals == [module.SSH_KEEPALIVE_INTERVAL]

    for transport in (None, Transport(False)):
        with pytest.raises(RuntimeError, match="SSH transport is not active"):
            module.configure_ssh_transport(
                types.SimpleNamespace(get_transport=lambda transport=transport: transport)
            )


def test_staging_retries_on_one_sftp_channel_and_byte_verifies(monkeypatch):
    module = load_module()
    payload = b"verified payload"
    stored = bytearray()
    opens = []
    writes = 0

    class RemoteFile:
        def __init__(self, mode):
            self.mode = mode

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, data):
            nonlocal writes
            writes += 1
            if writes == 1:
                raise OSError("transient write failure")
            stored[:] = data

        def read(self):
            return bytes(stored)

    class SFTP:
        def get_channel(self):
            return types.SimpleNamespace(closed=False)

        def open(self, path, mode):
            opens.append((path, mode))
            return RemoteFile(mode)

    commands = []
    fsyncs = []
    sleeps = []
    client = types.SimpleNamespace(get_transport=lambda: types.SimpleNamespace(is_active=lambda: True))
    sftp = SFTP()
    transaction = {"stage_root": module.REMOTE_ROOT + "/tx/stage"}
    remote = module.REMOTE_ROOT + "/static/index.html"
    monkeypatch.setattr(module, "command", lambda *args: commands.append(args[1]))
    monkeypatch.setattr(module, "fsync_remote_file", lambda *args: fsyncs.append(args[1]))
    monkeypatch.setattr(module.time, "sleep", lambda seconds: sleeps.append(seconds))

    staged = module.stage_file_resilient(
        client, sftp, module.BASE / "static" / "index.html", remote,
        transaction, payload,
    )

    assert writes == 2
    assert [mode for _, mode in opens] == ["wb", "wb", "rb"]
    assert sleeps == [2]
    assert fsyncs == [staged]
    assert any(command.startswith("chmod 0600") for command in commands)


@pytest.mark.parametrize("ssh_active,channel_closed", [(False, False), (True, True)])
def test_staging_does_not_retry_a_closed_connection(monkeypatch, ssh_active, channel_closed):
    module = load_module()
    opens, sleeps = [], []
    client = types.SimpleNamespace(get_transport=lambda: types.SimpleNamespace(is_active=lambda: ssh_active))

    class SFTP:
        def get_channel(self):
            return types.SimpleNamespace(closed=channel_closed)

        def open(self, path, mode):
            opens.append((path, mode))
            raise OSError("Socket is closed")

    monkeypatch.setattr(module, "command", lambda *args: "")
    monkeypatch.setattr(module.time, "sleep", sleeps.append)
    transaction = {"stage_root": module.REMOTE_ROOT + "/tx/stage"}
    with pytest.raises(RuntimeError, match="upload aborted before live file replacement") as failure:
        module.stage_file_resilient(client, SFTP(), Path("payload"), module.REMOTE_ROOT + "/payload",
                                    transaction, b"immutable payload")
    assert isinstance(failure.value.__cause__, OSError)
    assert len(opens) == 1 and sleeps == []
    assert opens[0][0] == module.REMOTE_ROOT + "/tx/stage/payload"


def test_default_release_fails_closed_without_the_remote_drain_contract():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert "if bootstrap_drain_contract:" in deploy
    default_branch = deploy.split("if not bootstrap_drain_contract:", 1)[1].split(
        "isolate_watchdog_or_restore", 1
    )[0]
    assert default_branch.index("drain_enabled = True") < default_branch.index(
        "enable_remote_release_drain(client)"
    )


def test_release_contract_prechecks_happen_before_watchdog_or_stop():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    acquire = deploy.index("acquire_release_lock(client, transaction)")
    precondition = deploy.index("require_bootstrap_drain_contract_absent(client)", acquire)
    bootstrap = deploy.index("snapshot_bootstrap_drain_contract(client, transaction)", precondition)
    persistent = deploy.index("require_persistent_release_drain_contract(client)", acquire)
    manager = deploy.index("require_release_start_draining_unset(client)", persistent)
    watchdog = deploy.index("capture_watchdog_state(client)", manager)
    stop = deploy.index('command(client, "sudo systemctl stop comfy-panel"', watchdog)
    assert acquire < precondition < bootstrap < manager < watchdog < stop
    assert acquire < persistent < manager < watchdog < stop


def test_bootstrap_is_explicit_and_installs_token_without_returning_it():
    module = load_module()
    args = module.parse_args(["--bootstrap-drain-contract"])
    assert args.bootstrap_drain_contract is True
    source = SCRIPT.read_text(encoding="utf-8")
    snapshot = source.split("def snapshot_bootstrap_drain_contract", 1)[1].split(
        "def require_persistent_release_drain_contract", 1
    )[0]
    bootstrap = source.split("def install_bootstrap_drain_contract", 1)[1].split(
        "def restore_bootstrap_drain_contract", 1
    )[0]
    assert "bootstrap-drain-state.json" in snapshot
    assert "START_PATH" in snapshot
    assert "created_directories" in snapshot
    assert "bootstrap state readback mismatch" in snapshot
    assert "bootstrap state metadata mismatch" in snapshot
    assert "PANEL_RELEASE_TOKEN=" in bootstrap
    assert "secrets.token_urlsafe" in bootstrap
    assert "bootstrap drain contract is already initialized" in bootstrap
    assert "base64.b64encode" not in bootstrap
    assert "bootstrap token readback mismatch" in bootstrap
    assert "bootstrap drop-in readback mismatch" in bootstrap
    assert "print(" not in bootstrap
    assert "fsync" in bootstrap


def test_bootstrap_dropin_has_real_systemd_directive_lines():
    module = load_module()
    assert module.RELEASE_DRAIN_DROPIN_BYTES == (
        b"[Service]\n"
        b"EnvironmentFile=/etc/comfy-panel/release.env\n"
    )
    assert module.RELEASE_DRAIN_DROPIN_BYTES.splitlines() == [
        b"[Service]",
        b"EnvironmentFile=/etc/comfy-panel/release.env",
    ]
    assert module.RELEASE_START_DRAIN_DROPIN_BYTES.splitlines() == [
        b"[Service]",
        b"Environment=PANEL_RELEASE_DRAIN_ON_START=1",
    ]


def test_bootstrap_fence_blocks_only_non_loopback_panel_admission_and_survives_reboot():
    module = load_module()
    config = module.BOOTSTRAP_FENCE_CONFIG_BYTES.decode("ascii")
    unit = module.BOOTSTRAP_FENCE_UNIT_BYTES.decode("ascii")

    assert "table inet comfy_panel_release_fence" in config
    assert 'iifname != "lo" tcp dport 8189 reject with tcp reset' in config
    assert "dport 22" not in config and "policy drop" not in config
    assert "DefaultDependencies=no" in unit
    assert "Before=comfy-panel.service" in unit
    assert "After=network-pre.target nftables.service firewalld.service ufw.service" in unit
    assert "RequiredBy=comfy-panel.service" in unit
    assert "WantedBy=multi-user.target" not in unit
    assert module.BOOTSTRAP_FENCE_ENABLE_LINK == (
        "/etc/systemd/system/comfy-panel.service.requires/"
        "comfy-panel-bootstrap-fence.service"
    )
    assert "RemainAfterExit=yes" in unit
    assert "/usr/sbin/nft -f " in unit
    assert "/usr/sbin/nft delete table inet comfy_panel_release_fence" in unit


def test_bootstrap_fence_precheck_and_remote_helpers_compile(monkeypatch):
    module = load_module()
    commands = []
    states = iter(["absent", "active", "active", "absent"])
    monkeypatch.setattr(module, "probe_bootstrap_fence", lambda client: next(states))
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        commands.append(text) or "")

    compile(module._bootstrap_fence_probe_source(), "<bootstrap-fence-probe>", "exec")
    module.require_bootstrap_fence_capability_absent(object())
    module.arm_bootstrap_fence(object())
    module.disarm_bootstrap_fence(object())
    embedded = [shlex.split(text)[3] for text in commands if text.startswith("sudo python3 -c ")]
    assert len(embedded) == 3
    for index, script in enumerate(embedded):
        compile(script, f"<bootstrap-fence-helper-{index}>", "exec")


def test_bootstrap_fence_exact_probe_requires_fail_closed_panel_dependency():
    module = load_module()
    probe = module._bootstrap_fence_probe_source()

    assert "comfy-panel.service.requires" in probe
    assert "panel_show('Requires')" in probe
    assert "required dependency mismatch" in probe
    assert "Before" in probe and "After" in probe and "comfy-panel.service" in probe
    assert all(name in probe for name in (
        "network-pre.target", "nftables.service", "firewalld.service", "ufw.service",
    ))
    assert "enable link mismatch" in probe


def test_bootstrap_fence_arm_reconciles_a_lost_command_response(monkeypatch):
    module = load_module()
    calls = []
    monkeypatch.setattr(module, "command", lambda *args, **kwargs:
                        calls.append("arm") or (_ for _ in ()).throw(RuntimeError("lost response")))
    monkeypatch.setattr(module, "probe_bootstrap_fence", lambda client: "active")

    module.arm_bootstrap_fence(object())
    assert calls == ["arm"]


def test_bootstrap_fence_disarm_repairs_owned_partial_state(monkeypatch):
    module = load_module()
    probes = iter([RuntimeError("partial owned state"), "absent"])
    cleanup = []

    def probe(client):
        value = next(probes)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(module, "probe_bootstrap_fence", probe)
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        cleanup.append(text) or "")
    module.disarm_bootstrap_fence(object())

    assert len(cleanup) == 1
    embedded = shlex.split(cleanup[0])[3]
    assert "cleanup target mismatch" in embedded
    assert "cleanup nft rule mismatch" in embedded
    assert "still_present" in embedded
    assert "comfy-panel.service.requires" in embedded
    assert "cleanup link mismatch" in embedded
    unlink = embedded.index("link.unlink()")
    reload = embedded.index("systemctl','daemon-reload", unlink)
    stop = embedded.index("systemctl','stop',unit_name", reload)
    assert unlink < reload < stop
    assert "systemctl','disable','--now" not in embedded
    assert "panel stopped while stopping bootstrap fence" in embedded


def test_bootstrap_fence_arm_persists_required_link_before_unit_payload(monkeypatch):
    module = load_module()
    commands = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        commands.append(text) or "")
    monkeypatch.setattr(module, "probe_bootstrap_fence", lambda client: "active")

    module.arm_bootstrap_fence(object())
    embedded = shlex.split(commands[0])[3]
    link = embedded.index("os.symlink(str(unit),tmp)")
    dependency = embedded.index("required dependency was not loaded", link)
    payload = embedded.index("f=open(tmp,'wb')", dependency)
    start = embedded.index("systemctl','start',unit_name", payload)
    assert link < dependency < payload < start
    assert "link_parent.is_symlink()" in embedded
    assert "systemctl','enable','--now" not in embedded


def test_fenced_loopback_idle_rejects_busy_work_without_stopping(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, "command", lambda *args, **kwargs:
                        '{"ok":true,"cloud_busy":false,"local_busy":false,"api_busy":true}')
    with pytest.raises(module.ReleaseBusyError, match="api_busy"):
        module.require_loopback_idle(object(), "fenced", samples=1, interval=0)


def test_panel_stop_reconciles_a_lost_response(monkeypatch):
    module = load_module()
    calls = []

    def command(client, text, timeout=240):
        calls.append(text)
        if text == "sudo systemctl stop comfy-panel":
            raise RuntimeError("lost response")
        return "inactive\n"

    monkeypatch.setattr(module, "command", command)
    module.stop_panel_resilient(object())
    assert calls == ["sudo systemctl stop comfy-panel", "systemctl is-active comfy-panel || true"]


def test_bootstrap_deploy_orders_fence_loopback_stop_and_reopen():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    capability = deploy.index("require_bootstrap_fence_capability_absent(client)")
    snapshot = deploy.index("snapshot_bootstrap_drain_contract(client, transaction)")
    arm = deploy.index("arm_bootstrap_fence(client)")
    loopback_idle = deploy.index("require_loopback_idle(", arm)
    stop = deploy.index("stop_panel_resilient(client)", loopback_idle)
    start = deploy.index('command(client, "sudo systemctl start comfy-panel"', stop)
    drain = deploy.index("wait_for_remote_release_drain(client)", start)
    disarm = deploy.index("disarm_bootstrap_fence(client)", drain)
    public_live = deploy.index("wait_for_live(public_base", disarm)
    assert capability < snapshot < arm < loopback_idle < stop < start < drain < disarm < public_live


def test_bootstrap_rollback_keeps_fence_until_watchdog_restore_and_public_health():
    source = SCRIPT.read_text(encoding="utf-8")
    rollback = source.split("def rollback_release(", 1)[1].split(
        "def emergency_stop_after_failed_release", 1
    )[0]
    start = rollback.index('command(client, "sudo systemctl start comfy-panel"')
    loopback = rollback.index("wait_for_loopback_live", start)
    assert "disarm_bootstrap_fence" not in rollback
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    rolling_back = deploy.index('write_transaction_phase(client, transaction, "rolling-back")')
    restore = deploy.index("restore_watchdog_state(client, watchdog_state)", rolling_back)
    disarm = deploy.index("disarm_bootstrap_fence(client)", restore)
    public = deploy.index("legacy_live = wait_for_live(", disarm)
    assert start < loopback and restore < disarm < public


def test_restart_drain_uses_a_durable_dropin_and_effective_config_readback():
    source = SCRIPT.read_text(encoding="utf-8")
    helper = source.split("def set_release_start_draining", 1)[1].split(
        "def install_bootstrap_drain_contract", 1
    )[0]
    assert "RELEASE_START_DRAIN_DROPIN_FILE" in helper
    assert "os.replace" in helper and "os.fsync" in helper
    assert "systemctl','daemon-reload" in helper
    assert "DropInPaths" in helper and "Environment" in helper
    assert "set-environment" not in helper
    assert "show-environment" not in helper


def test_bootstrap_precondition_is_checked_before_snapshot_uncertainty():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    precondition = deploy.index("require_bootstrap_drain_contract_absent(client)")
    uncertainty = deploy.index("rollback_uncertain = True", precondition)
    snapshot = deploy.index("snapshot_bootstrap_drain_contract(client, transaction)")
    assert precondition < uncertainty < snapshot


def test_bootstrap_restore_removes_start_dropin_before_restarting_legacy():
    source = SCRIPT.read_text(encoding="utf-8")
    rollback = source.split("def rollback_release(", 1)[1].split(
        "def emergency_stop_after_failed_release", 1
    )[0]
    restore = rollback.index("restore_bootstrap_drain_contract(client, transaction)")
    restart = rollback.index('command(client, "sudo systemctl start comfy-panel"')
    assert restore < restart


def test_remote_drain_token_is_read_inside_remote_process_only():
    source = SCRIPT.read_text(encoding="utf-8")
    helper = source.split("def set_remote_release_drain", 1)[1].split(
        "def enable_remote_release_drain", 1
    )[0]
    assert "/proc/" in helper and "/environ" in helper
    assert "'Authorization':'Bearer '+token" in helper
    assert "PANEL_RELEASE_TOKEN" in helper
    assert "creds" not in helper


def test_remote_drain_and_bootstrap_embedded_python_compile(monkeypatch):
    module = load_module()
    commands = []

    def fake_command(client, text, timeout=240):
        commands.append(text)
        if "release-drain" in text:
            return '{"draining":true,"cloud_busy":false,"local_busy":false,"api_busy":false}'
        return ""

    monkeypatch.setattr(module, "command", fake_command)
    module.set_remote_release_drain(object(), True)
    module.require_bootstrap_drain_contract_absent(object())
    module.snapshot_bootstrap_drain_contract(object(), {"root": "/tmp/release"})
    module.require_persistent_release_drain_contract(object())
    module.require_release_start_draining_unset(object())
    module.set_release_start_draining(object(), True)
    module.install_bootstrap_drain_contract(object(), {"root": "/tmp/release"})
    embedded = [shlex.split(text)[3] for text in commands if text.startswith("sudo python3 -c ")]
    assert len(embedded) == 7
    for index, script in enumerate(embedded):
        compile(script, f"<remote-release-script-{index}>", "exec")


def test_enabled_drain_with_busy_work_is_undone_and_rejected(monkeypatch):
    module = load_module()
    calls = []

    def set_drain(client, enabled, require_start_draining=False):
        calls.append(enabled)
        return {
            "draining": enabled,
            "cloud_busy": enabled,
            "local_busy": False,
            "api_busy": False,
        }

    monkeypatch.setattr(module, "set_remote_release_drain", set_drain)
    with pytest.raises(RuntimeError, match="cloud_busy"):
        module.enable_remote_release_drain(object())
    assert calls == [True, False]


def test_restarted_drain_wait_never_retries_active_work(monkeypatch):
    module = load_module()
    calls = []
    monkeypatch.setattr(module, "enable_remote_release_drain", lambda client, undo_if_busy=True,
                        require_start_draining=False:
                        calls.append((undo_if_busy, require_start_draining)) or (_ for _ in ()).throw(
                            module.ReleaseBusyError("api_busy")))
    with pytest.raises(module.ReleaseBusyError, match="api_busy"):
        module.wait_for_remote_release_drain(object(), timeout=60)
    assert calls == [(False, True)]


def test_restarted_drain_missing_process_flag_fails_without_retry(monkeypatch):
    module = load_module()
    sleeps = []
    monkeypatch.setattr(module, "command", lambda *args, **kwargs:
                        (_ for _ in ()).throw(RuntimeError("remote command failed (78): ")))
    monkeypatch.setattr(module.time, "sleep", lambda seconds: sleeps.append(seconds))
    with pytest.raises(module.ReleaseDrainContractError, match="did not inherit"):
        module.wait_for_remote_release_drain(object(), timeout=60)
    assert sleeps == []


def test_post_start_busy_keeps_admission_draining(monkeypatch):
    module = load_module()
    calls = []

    def set_drain(client, enabled, require_start_draining=False):
        calls.append(enabled)
        return {
            "draining": enabled,
            "cloud_busy": False,
            "local_busy": False,
            "api_busy": enabled,
        }

    monkeypatch.setattr(module, "set_remote_release_drain", set_drain)
    with pytest.raises(module.ReleaseBusyError, match="api_busy"):
        module.enable_remote_release_drain(object(), undo_if_busy=False)
    assert calls == [True]


def test_backup_rejects_symlink_or_other_non_regular_release_targets(monkeypatch):
    module = load_module()

    class FakeSFTP:
        def lstat(self, path):
            return types.SimpleNamespace(st_mode=stat_mode)

    monkeypatch.setattr(module, "command", lambda *args, **kwargs: "")
    transaction = {"backup_root": module.REMOTE_ROOT + "/tx/backup"}
    for stat_mode in (0o120777, 0o040755):
        with pytest.raises(RuntimeError, match="not a regular file"):
            module.backup_release(
                object(), FakeSFTP(), [module.REMOTE_ROOT + "/server.py"], transaction,
            )


def test_mutating_release_rolls_back_base_exceptions_before_unlocking():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    handler = deploy.split('command(client, "sudo systemctl stop comfy-panel"', 1)[1]

    assert "except BaseException:" in handler
    assert "rollback_uncertain = True" in handler
    assert "rollback_uncertain = False" in handler


def _exercise_interrupted_deploy(monkeypatch, tmp_path, rollback_error=None,
                                 final_idle_error=None, isolation_error=None,
                                 restore_error=None, acquire_error=None,
                                 fence_error=None, drained_idle_error=None,
                                 rollback_disconnect=False):
    module = load_module()
    local = tmp_path / "payload"
    local.write_bytes(b"new")
    remote = module.REMOTE_ROOT + "/payload"
    events = []
    disconnected = []

    class FakeSFTP:
        def posix_rename(self, source, destination):
            events.append("swap")
            raise KeyboardInterrupt()

        def close(self):
            events.append("sftp-close")

    class FakeClient:
        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, *args, **kwargs):
            events.append("connect")

        def get_transport(self):
            return types.SimpleNamespace(
                is_active=lambda: not disconnected,
                set_keepalive=lambda interval: events.append(("keepalive", interval)),
            )

        def open_sftp(self):
            return FakeSFTP()

        def close(self):
            events.append("client-close")

    fake_paramiko = types.SimpleNamespace(
        Ed25519Key=types.SimpleNamespace(
            from_private_key_file=lambda path: object(),
        ),
        MissingHostKeyPolicy=object,
        SSHException=RuntimeError,
        SSHClient=FakeClient,
    )
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)
    def idle(*args, **kwargs):
        events.append("idle")

    monkeypatch.setattr(module, "require_public_idle", idle)
    monkeypatch.setattr(module, "require_bootstrap_fence_capability_absent",
                        lambda *args: events.append("fence-capability"))
    def arm_fence(*args):
        events.append("fence-on")
        if fence_error is not None:
            raise fence_error
    monkeypatch.setattr(module, "arm_bootstrap_fence", arm_fence)
    monkeypatch.setattr(module, "disarm_bootstrap_fence",
                        lambda *args: events.append("fence-off"))
    monkeypatch.setattr(module, "probe_bootstrap_fence", lambda *args: "active")
    def loopback_idle(*args, **kwargs):
        events.append("loopback-idle")
        if final_idle_error is not None:
            raise final_idle_error
    monkeypatch.setattr(module, "require_loopback_idle", loopback_idle)
    monkeypatch.setattr(module, "stop_panel_resilient",
                        lambda *args: events.append("panel-stop"))
    monkeypatch.setattr(module, "enable_remote_release_drain",
                        lambda *args: events.append("drain-on"))
    def drained_idle(*args, **kwargs):
        events.append("drained-idle")
        if drained_idle_error is not None:
            raise drained_idle_error
    monkeypatch.setattr(module, "require_drained_idle", drained_idle)
    monkeypatch.setattr(module, "set_remote_release_drain",
                        lambda client, enabled: events.append("drain-on" if enabled else "drain-off"))
    monkeypatch.setattr(module, "set_release_start_draining",
                        lambda client, enabled: events.append("start-drain-on" if enabled else "start-drain-off"))
    monkeypatch.setattr(module.pathlib.Path, "read_text", lambda self, **kwargs:
                        '{"host":"test","port":22,"user":"test","password":"test"}')
    def acquire(*args):
        events.append("lock")
        if acquire_error is not None:
            raise acquire_error

    monkeypatch.setattr(module, "acquire_release_lock", acquire)
    monkeypatch.setattr(module, "release_release_lock", lambda *args: events.append("unlock"))
    monkeypatch.setattr(module, "capture_watchdog_state", lambda *args: {key: None for key in module.WATCHDOG_STATE_KEYS})
    monkeypatch.setattr(module, "stage_file_resilient", lambda *args: None)
    monkeypatch.setattr(module, "backup_release", lambda *args: {
        remote: {"exists": True, "sha256": "a" * 64, "mode": 0o644}
    })
    monkeypatch.setattr(module, "write_transaction_phase", lambda client, tx, phase: events.append(phase))
    isolation_calls = []
    def isolate(*args):
        label = "isolate-first" if not isolation_calls else "isolate-rollback"
        isolation_calls.append(label)
        events.append(label)
        if isolation_error is not None and len(isolation_calls) == 1:
            raise isolation_error

    def restore(*args):
        events.append("restore")
        if restore_error is not None:
            raise restore_error

    monkeypatch.setattr(module, "isolate_watchdog", isolate)
    monkeypatch.setattr(module, "restore_watchdog_state", restore)
    monkeypatch.setattr(module, "cleanup_release_transaction", lambda *args: events.append("cleanup"))
    monkeypatch.setattr(module, "emergency_stop_after_failed_release",
                        lambda *args: events.append("emergency-stop"))

    def rollback(*args, **kwargs):
        events.append("rollback")
        if rollback_disconnect:
            disconnected.append(True)
        if rollback_error is not None:
            raise rollback_error

    monkeypatch.setattr(module, "rollback_release", rollback)
    def command(client, text, **kwargs):
        if "systemctl stop comfy-panel" in text:
            events.append("panel-stop")
        return ""

    monkeypatch.setattr(module, "command", command)

    with pytest.raises(BaseException):
        module.deploy(
            {local: remote}, {local: b"new"}, public_base="http://panel",
            bootstrap_drain_contract=final_idle_error is not None,
        )
    return events


def test_keyboard_interrupt_unlocks_only_after_verified_rollback(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(monkeypatch, tmp_path)
    assert events.index("swap") < events.index("rollback") < events.index("restore")
    assert events.index("restore") < events.index("rolled-back") < events.index("unlock")
    assert not {"fence-capability", "fence-on", "fence-off", "loopback-idle"}.intersection(events)


def test_work_seen_while_drained_reopens_admission_without_stopping(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path,
        drained_idle_error=RuntimeError("drained-pre-stop: active generation backend(s): api_busy"),
    )
    # The default path never asks the login-gated public health.
    assert "idle" not in events
    assert events.index("start-drain-on") < events.index("drain-on") < events.index("drained-idle")
    assert events.index("drained-idle") < events.index("drain-off") < events.index("start-drain-off")
    assert events.index("start-drain-off") < events.index("unlock")
    assert not {"isolate-first", "panel-stop", "swap", "rollback", "emergency-stop"}.intersection(events)


def test_keyboard_interrupt_during_isolation_restores_once_then_unlocks(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, isolation_error=KeyboardInterrupt(),
    )
    assert events.count("restore") == 1
    assert events.index("isolate-first") < events.index("restore") < events.index("unlock")
    assert "panel-stop" not in events
    assert "swap" not in events


def test_keyboard_interrupt_during_isolation_keeps_lock_if_restore_fails(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, isolation_error=KeyboardInterrupt(),
        restore_error=RuntimeError("restore failed"),
    )
    assert events.count("restore") == 1
    assert "unlock" not in events
    assert "panel-stop" not in events


def test_lost_acquire_response_uses_owner_verified_unlock(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, acquire_error=KeyboardInterrupt(),
    )
    assert events.index("lock") < events.index("unlock") < events.index("client-close")
    assert "panel-stop" not in events


def test_keyboard_interrupt_keeps_lock_when_rollback_fails(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, rollback_error=RuntimeError("rollback failed")
    )
    assert "rollback" in events
    assert "rollback-failed" in events
    assert "emergency-stop" in events
    assert "start-drain-off" not in events
    assert "unlock" not in events


def test_uncertain_disconnected_rollback_never_reconnects_to_unlock(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, rollback_error=OSError("rollback response lost"),
        rollback_disconnect=True,
    )
    assert "rollback-failed" in events and "unlock" not in events
    assert events.count("connect") == 1


def test_new_job_at_final_idle_gate_restores_watchdog_without_stopping_panel(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, final_idle_error=RuntimeError("cloud_busy"),
    )
    assert "restore" in events
    assert "swap" not in events
    assert "rollback" not in events
    assert "panel-stop" not in events
    assert "unlock" in events
    assert events.index("fence-on") < events.index("loopback-idle")
    assert events.index("restore") < events.index("fence-off") < events.index("unlock")


def test_bootstrap_restore_failure_keeps_fence_stops_and_retains_lock(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, final_idle_error=RuntimeError("cloud_busy"),
        restore_error=RuntimeError("watchdog restore failed"),
    )
    assert "fence-off" not in events
    assert "emergency-stop" in events
    assert "unlock" not in events


def test_keyboard_interrupt_while_arming_bootstrap_fence_restores_before_unlock(monkeypatch, tmp_path):
    events = _exercise_interrupted_deploy(
        monkeypatch, tmp_path, final_idle_error=RuntimeError("bootstrap mode"),
        fence_error=KeyboardInterrupt(),
    )
    assert events.index("fence-on") < events.index("restore") < events.index("fence-off")
    assert "panel-stop" not in events
    assert "swap" not in events
    assert "unlock" in events


def test_emergency_stop_verifies_panel_and_watchdog_are_inactive(monkeypatch):
    module = load_module()
    calls = []

    def command(client, text, timeout=240):
        calls.append(text)
        if "is-active comfy-panel || true" in text:
            return "inactive\n"
        return ""

    monkeypatch.setattr(module, "command", command)
    monkeypatch.setattr(module, "watchdog_isolation_state", lambda client:
                        ("inactive", "disabled", "inactive", "masked-runtime"))
    module.emergency_stop_after_failed_release(object())
    assert any("systemctl stop comfy-panel" in text for text in calls)


def test_watchdog_isolation_accepts_a_clean_host_without_units(monkeypatch):
    module = load_module()

    def command(client, text, timeout=240):
        if text.startswith("python3 -c"):
            return "inactive\nnot-found\ninactive\nnot-found\n"
        return ""

    monkeypatch.setattr(module, "command", command)
    module.isolate_watchdog(object())


def test_rollback_preparation_failure_always_attempts_emergency_stop():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    rollback_handler = deploy.split("except BaseException as rollback_error:", 1)[1]
    assert rollback_handler.index("emergency_stop_after_failed_release(client)") < rollback_handler.index(
        'write_transaction_phase(client, transaction, "rollback-failed")'
    )


def test_transport_cleanup_cannot_skip_release_lock_cleanup():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    cleanup = deploy.split("        cleanup_errors = []", 1)[1]
    sftp_close = cleanup.index("sftp.close()")
    lock_release = cleanup.index("release_release_lock(client, transaction)")
    client_close = cleanup.index("client.close()")
    assert sftp_close < lock_release < client_close
    assert "except BaseException as error:" in cleanup[:lock_release]
    assert "finally:" in cleanup[lock_release:client_close]


def test_remote_lock_and_transaction_directory_entries_are_fsynced(monkeypatch):
    module = load_module()
    calls = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        calls.append(text) or "")
    transaction = {
        "id": "reviewed-release",
        "root": module.RELEASE_TRANSACTIONS_DIR + "/reviewed-release",
        "stage_root": module.RELEASE_TRANSACTIONS_DIR + "/reviewed-release/stage",
        "backup_root": module.RELEASE_TRANSACTIONS_DIR + "/reviewed-release/backup",
    }
    module.acquire_release_lock(object(), transaction)
    module.release_release_lock(object(), transaction)
    assert "os.fsync" in calls[0]
    assert module.RELEASE_TRANSACTIONS_DIR in calls[0]
    assert module.REMOTE_ROOT in calls[0]
    assert "os.fsync" in calls[1]


def test_live_swap_and_rollback_are_fsynced_before_phase_or_restart():
    source = SCRIPT.read_text(encoding="utf-8")
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    rollback = source.split("def rollback_release(", 1)[1].split("def fetch_json", 1)[0]

    swap = deploy.split("for remote in remote_paths:", 1)[1].split("for local, remote in files.items():", 1)[0]
    # 2026-11-18: chmod+fsync for the whole set in one remote call (was two SSH channels per file
    # while the panel was stopped; the link dropped mid-swap and left production down).
    assert "finalize_swapped_files(client, swapped)" in swap
    assert "command(client" not in swap.split("except Exception:", 1)[0]
    assert 'rollback_temp = remote + ".rollback-"' in rollback
    assert "fsync_remote_file(client, rollback_temp)" in rollback
    assert "mv -f --" in rollback
    assert "fsync_remote_file(client, remote)" in rollback
    assert "fsync_remote_directory" in rollback


def test_swap_finalize_and_live_digest_scripts_run_in_one_call_each(tmp_path):
    module = load_module()
    a = tmp_path / "a.txt"
    b = tmp_path / "sub" / "b.js"
    b.parent.mkdir()
    a.write_bytes(b"alpha")
    b.write_bytes(b"beta")
    calls = []

    def run(client, text, **kwargs):
        calls.append(text)
        code = shlex.split(text)[2]
        if os.name == "nt" and "SWAP_FINALIZED" in code:
            compile(code, "finalize", "exec")  # directory fsync needs POSIX; check it compiles
            return "SWAP_FINALIZED 2"
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout

    original = module.command
    module.command = run
    try:
        module.finalize_swapped_files(None, [(str(a), 0o640), (str(b), 0o644)])
        digests = module.remote_release_digests(None, [str(a), str(b)])
        with pytest.raises(RuntimeError, match="invalid release mode"):
            module.finalize_swapped_files(None, [(str(a), 0o17777)])
    finally:
        module.command = original
    assert len(calls) == 2
    assert digests == {str(a): hashlib.sha256(b"alpha").hexdigest(), str(b): hashlib.sha256(b"beta").hexdigest()}
    if os.name != "nt":
        assert stat.S_IMODE(a.stat().st_mode) == 0o640


def test_watchdog_restore_is_durable_and_verified():
    source = SCRIPT.read_text(encoding="utf-8")
    capture = source.split("def capture_watchdog_state", 1)[1].split("def restore_watchdog_state", 1)[0]
    restore = source.split("def restore_watchdog_state", 1)[1].split("def remove_watchdog_units", 1)[0]

    for mode_key in ("service_mode", "timer_mode", "executable_mode"):
        assert mode_key in capture
    assert "os.fsync" in restore
    assert "os.replace" in restore
    assert "verify_watchdog_state(client, state)" in restore
    assert "p.is_symlink()" in capture
    assert "info.st_uid != 0 or info.st_gid != 0" in capture


def test_watchdog_snapshot_rejects_unrestorable_or_malformed_states_before_mutation(monkeypatch):
    module = load_module()
    valid = {
        "service_exists": False, "service_b64": "", "service_mode": None,
        "timer_exists": False, "timer_b64": "", "timer_mode": None,
        "executable_exists": False, "executable_b64": "", "executable_mode": None,
        "service_active": "inactive", "service_enabled": "static",
        "timer_active": "active", "timer_enabled": "enabled",
    }
    calls = []
    monkeypatch.setattr(module, "command", lambda *args, **kwargs: calls.append(args[1]) or "")
    for field, value in (
        ("service_active", "failed"),
        ("timer_enabled", "linked-runtime"),
        ("service_b64", "not base64!"),
    ):
        invalid = dict(valid)
        invalid[field] = value
        if field == "service_b64":
            invalid["service_exists"] = True
            invalid["service_mode"] = 0o644
        with pytest.raises(RuntimeError, match="watchdog"):
            module.restore_watchdog_state(object(), invalid)
    assert calls == []


def test_watchdog_install_is_fsynced_before_commit_and_runtime_enable_is_preserved():
    source = SCRIPT.read_text(encoding="utf-8")
    install = source.split("def install_watchdog_units", 1)[1].split("def watchdog_isolation_state", 1)[0]
    restore = source.split("def restore_watchdog_state", 1)[1].split("def remove_watchdog_units", 1)[0]
    deploy = source.split("def deploy(", 1)[1].split("def parse_args(", 1)[0]
    assert "fsync_remote_file(client, path)" in install
    assert install.index("fsync_remote_file(client, path)") < install.index("systemctl daemon-reload")
    assert "fsync_systemd_unit_state(client)" in install
    assert "systemctl unmask --runtime" in install
    assert "sudo systemctl start comfy-panel-watchdog.service" in install
    assert "watchdog service execution verification failed" in install
    assert 'enable_flag = "--runtime " if enabled == "enabled-runtime"' in restore
    assert "systemctl unmask --runtime" in restore
    assert deploy.index("install_watchdog_units(client)") < deploy.index(
        'write_transaction_phase(client, transaction, "committed")'
    )


def test_watchdog_effective_contract_embedded_python_compiles(monkeypatch):
    module = load_module()
    commands = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        commands.append(text) or "")
    module.verify_installed_watchdog_contract(object())
    assert len(commands) == 1 and commands[0].startswith("sudo python3 -c ")
    compile(shlex.split(commands[0])[3], "<watchdog-effective-contract>", "exec")


def test_legacy_deploy_entrypoints_are_inert_and_do_not_load_secrets():
    legacy = (
        "tools/deploy.py",
        "tools/deploy_nff_motion_release.py",
        "tools/deploy_liuli_realcomic_release.py",
        "tools/deploy_ui_branch.py",
    )
    forbidden = (
        "paramiko",
        "creds.json",
        "PANEL_TOKEN.txt",
        "AutoAddPolicy",
        "DEEPSEEK_API_KEY",
        "open_sftp",
        "systemctl",
    )
    for relative in legacy:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "RETIRED_DEPLOY_MESSAGE" in text, relative
        assert "deploy_realism_release.py" in text, relative
        assert all(token not in text for token in forbidden), relative


def test_environment_files_are_ignored():
    patterns = {
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert ".env" in patterns
    assert ".env.*" in patterns


class _QuietHTTPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass


def _start_http_server(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def _stop_http_server(server):
    server.shutdown()
    server.server_close()


def test_public_fetch_accepts_normal_and_bounded_gzip_responses():
    module = load_module()
    plain = b"plain public response"
    compressed = gzip.compress(plain)

    class Handler(_QuietHTTPHandler):
        def do_GET(self):
            body = compressed if self.path == "/gzip" else plain
            self.send_response(200)
            if self.path == "/gzip":
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server, base = _start_http_server(Handler)
    try:
        assert module.fetch_bytes(base, "/plain", max_bytes=len(plain)) == plain
        assert module.fetch_bytes(
            base, "/gzip", accept_gzip=True, max_bytes=len(plain),
        ) == plain
    finally:
        _stop_http_server(server)


def test_public_fetch_rejects_declared_streamed_and_gzip_expansion_overflow():
    module = load_module()
    gzip_bomb = gzip.compress(b"x" * 4096)

    class Handler(_QuietHTTPHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path == "/declared":
                self.send_header("Content-Length", "4096")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                return
            if self.path == "/gzip-bomb":
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(gzip_bomb)))
                self.end_headers()
                self.wfile.write(gzip_bomb)
                return
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"streamed body without a declared length")
            self.close_connection = True

    server, base = _start_http_server(Handler)
    try:
        with pytest.raises(RuntimeError, match="exceeds byte limit"):
            module.fetch_bytes(base, "/declared", max_bytes=8)
        # Windows curl can surface a no-length overflow as CURLE_RECV_ERROR
        # after aborting the socket; both outcomes remain fail-closed.
        with pytest.raises(RuntimeError, match="exceeds byte limit|public response download failed"):
            module.fetch_bytes(base, "/streamed", max_bytes=8)
        with pytest.raises(RuntimeError, match="gzip response exceeds"):
            module.fetch_bytes(
                base, "/gzip-bomb", accept_gzip=True, max_bytes=128,
            )
    finally:
        _stop_http_server(server)


def test_public_fetch_kills_a_no_length_slow_drip_at_the_wall_clock_deadline():
    module = load_module()

    class Handler(_QuietHTTPHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.03)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server, base = _start_http_server(Handler)
    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="verification timeout"):
            module.fetch_bytes(base, "/slow", timeout=0.2, max_bytes=4096)
        assert time.monotonic() - started < 1.5
    finally:
        _stop_http_server(server)


def test_public_verification_timeout_enters_rollback_and_reopens_drain(monkeypatch):
    module = load_module()
    local_paths = (
        module.BASE / "server.py",
        module.BASE / "config.json",
        module.BASE / "static" / "index.html",
        module.BASE / "static" / "realism.html",
        module.BASE / "static" / "previews" / "style-retro-manga-luxury.webp",
    )
    files = {
        local: module.REMOTE_ROOT + "/" + local.relative_to(module.BASE).as_posix()
        for local in local_paths
    }
    payloads = {local: ("payload:" + local.name).encode() for local in local_paths}
    remote_payloads = {files[local]: payloads[local] for local in local_paths}
    events = []

    class RemoteReader:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return self.data

    class FakeSFTP:
        def posix_rename(self, source, destination):
            events.append("swap")

        def open(self, path, mode):
            return RemoteReader(remote_payloads[path])

        def close(self):
            events.append("sftp-close")

    class FakeClient:
        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, *args, **kwargs):
            events.append("connect")

        def get_transport(self):
            return types.SimpleNamespace(
                is_active=lambda: True,
                set_keepalive=lambda interval: events.append(("keepalive", interval)),
            )

        def open_sftp(self):
            return FakeSFTP()

        def close(self):
            events.append("client-close")

    fake_paramiko = types.SimpleNamespace(
        Ed25519Key=types.SimpleNamespace(
            from_private_key_file=lambda path: object(),
        ),
        MissingHostKeyPolicy=object,
        SSHException=RuntimeError,
        SSHClient=FakeClient,
    )
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)
    monkeypatch.setattr(module.pathlib.Path, "read_text", lambda self, **kwargs:
                        '{"host":"test","port":22,"user":"test","password":"test"}')
    monkeypatch.setattr(module, "require_public_idle", lambda *args, **kwargs:
                        events.append("public-idle"))
    monkeypatch.setattr(module, "require_persistent_release_drain_contract", lambda *args: None)
    monkeypatch.setattr(module, "require_release_start_draining_unset", lambda *args: None)
    monkeypatch.setattr(module, "acquire_release_lock", lambda *args: events.append("lock"))
    monkeypatch.setattr(module, "release_release_lock", lambda *args: events.append("unlock"))
    monkeypatch.setattr(module, "capture_watchdog_state", lambda *args:
                        {key: None for key in module.WATCHDOG_STATE_KEYS})
    monkeypatch.setattr(module, "stage_file_resilient", lambda *args: None)
    monkeypatch.setattr(module, "backup_release", lambda *args: {
        remote: {"exists": True, "sha256": "a" * 64, "mode": 0o644}
        for remote in files.values()
    })
    monkeypatch.setattr(module, "write_transaction_phase", lambda client, tx, phase:
                        events.append(phase))
    monkeypatch.setattr(module, "set_release_start_draining", lambda client, enabled:
                        events.append("start-drain-on" if enabled else "start-drain-off"))
    monkeypatch.setattr(module, "enable_remote_release_drain", lambda *args:
                        events.append("drain-on"))
    monkeypatch.setattr(module, "set_remote_release_drain", lambda client, enabled:
                        events.append("drain-on" if enabled else "drain-off"))
    monkeypatch.setattr(module, "isolate_watchdog", lambda *args: events.append("isolate"))
    monkeypatch.setattr(module, "restore_watchdog_state", lambda *args: events.append("restore"))
    monkeypatch.setattr(module, "fsync_remote_file", lambda *args: None)
    monkeypatch.setattr(module, "finalize_swapped_files", lambda *args: events.append("finalize"))
    monkeypatch.setattr(module, "remote_release_digests", lambda client, remotes: {
        remote: hashlib.sha256(remote_payloads[remote]).hexdigest() for remote in remotes})
    monkeypatch.setattr(module, "require_drained_idle", lambda *args, **kwargs:
                        events.append("drained-idle"))
    monkeypatch.setattr(module, "wait_for_remote_release_drain", lambda *args: dict(IDLE_DRAINED))
    monkeypatch.setattr(module, "wait_for_live", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr(module, "remote_dreamapi_runtime", lambda *args: dict(READY_RUNTIME))
    monkeypatch.setattr(module, "require_release_workflow_names", lambda *args: None)
    monkeypatch.setattr(module, "verify_public_app_shell_release", lambda *args, **kwargs:
                        (_ for _ in ()).throw(RuntimeError(
                            "public large response verification timeout")))
    monkeypatch.setattr(module, "rollback_release", lambda *args, **kwargs:
                        events.append("rollback"))
    monkeypatch.setattr(module, "cleanup_release_transaction", lambda *args:
                        events.append("cleanup"))

    def command(client, text, **kwargs):
        if "systemctl stop comfy-panel" in text:
            events.append("panel-stop")
        if "systemctl start comfy-panel" in text:
            events.append("panel-start")
        return ""

    monkeypatch.setattr(module, "command", command)
    with pytest.raises(RuntimeError, match="verification timeout"):
        module.deploy(files, payloads, public_base="http://panel")

    assert "public-idle" not in events
    assert events.index("drain-on") < events.index("drained-idle") < events.index("isolate")
    assert events.index("panel-start") < events.index("rollback")
    assert events.index("rollback") < events.index("restore")
    assert events.index("restore") < events.index("drain-off")
    assert events.index("drain-off") < events.index("unlock")


READY_RUNTIME = {"dreamapi_configured": True, "dreamapi_connection_mode": "direct",
                 "dreamapi_endpoint_valid": True}


def _server_direct_endpoint_accepts(base_url):
    """Run server.py's own _dreamapi_request_endpoint for one direct base URL."""
    import ast
    import urllib.parse
    source = (ROOT / "server.py").read_text(encoding="utf-8")
    node = next(item for item in ast.parse(source).body
                if isinstance(item, ast.FunctionDef) and item.name == "_dreamapi_request_endpoint")
    scope = {"urllib": urllib, "DREAMAPI_CONNECTION_MODE": "direct",
             "DREAMAPI_BASE_URL": base_url.rstrip("/"), "DREAMAPI_EGRESS_URL": ""}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "server.py", "exec"), scope)
    try:
        scope["_dreamapi_request_endpoint"]()
    except ValueError:
        return False
    return True


def _dreamapi_runtime():
    scope = {}
    exec(load_module().DREAMAPI_RUNTIME_SOURCE, scope)
    return scope["dreamapi_runtime"]


@pytest.mark.parametrize("base_url", [
    "https://dreamapi.club", "https://dreamapi.club/", "https://dreamapi.club/v1",
    "http://127.0.0.1:18080", "http://[::1]:18080/v1", "http://dreamapi.club",
    "http://localhost:18080", "https://user:secret@dreamapi.club", "https://dreamapi.club/v2",
    "https://dreamapi.club?mode=x", "https://dreamapi.club#x", "https://dreamapi.club:notaport",
    "ftp://dreamapi.club", "", "https://user:secret@exa\uff03mple.com", "https://user:secret@[::1",
])
def test_dreamapi_runtime_mirrors_the_server_direct_endpoint_rules(base_url):
    runtime = _dreamapi_runtime()({b"DREAMAPI_BASE_URL": base_url.encode(), b"DREAMAPI_KEY": b"k"})
    assert runtime["dreamapi_endpoint_valid"] is _server_direct_endpoint_accepts(base_url)


def test_dreamapi_runtime_reports_booleans_and_mode_without_the_key():
    runtime = _dreamapi_runtime()
    secret = b"release-test-key-value"
    assert runtime({b"DREAMAPI_KEY": secret}) == READY_RUNTIME
    assert secret.decode() not in json.dumps(
        runtime({b"DREAMAPI_KEY": secret, b"DREAMAPI_BASE_URL": b"https://" + secret}))
    assert runtime({})["dreamapi_configured"] is False
    assert runtime({b"DREAMAPI_KEY": b"k", b"DREAMAPI_CONNECTION_MODE": b" workstation "}) == {
        "dreamapi_configured": True, "dreamapi_connection_mode": "workstation",
        "dreamapi_endpoint_valid": False}
    assert runtime({b"DREAMAPI_CONNECTION_MODE": b"proxy"})["dreamapi_connection_mode"] == "invalid"
    # urllib can raise with the raw netloc in its message; the parse stays inside the guard.
    for base_url in ("https://user:release-test-key-value@exa\uff03mple.com",
                     "https://user:release-test-key-value@[::1"):
        result = runtime({b"DREAMAPI_KEY": b"k", b"DREAMAPI_BASE_URL": base_url.encode("utf-8")})
        assert result["dreamapi_endpoint_valid"] is False
        assert "release-test-key-value" not in json.dumps(result)


def _remote_runtime_script(monkeypatch, module):
    seen = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240:
                        seen.append(text) or json.dumps(READY_RUNTIME))
    module.remote_dreamapi_runtime(object())
    return shlex.split(seen[0])[3]


def test_remote_dreamapi_runtime_script_prints_only_the_whitelisted_fields(monkeypatch, capsys):
    import pathlib
    import subprocess
    module = load_module()
    script = _remote_runtime_script(monkeypatch, module)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: types.SimpleNamespace(stdout="4242\n"))
    environ = ("DREAMAPI_KEY=release-test-key-value\0DREAMAPI_BASE_URL="
               "https://user:release-test-key-value@exa\uff03mple.com\0OTHER=release-test-key-value\0")
    monkeypatch.setattr(pathlib.Path, "read_bytes", lambda self: environ.encode("utf-8"))
    exec(script, {"__name__": "__remote__"})
    output = capsys.readouterr()
    assert "release-test-key-value" not in output.out + output.err
    assert json.loads(output.out) == {"dreamapi_configured": True, "dreamapi_connection_mode": "direct",
                                      "dreamapi_endpoint_valid": False}

    def unreadable(self):
        raise RuntimeError("DREAMAPI_KEY=release-test-key-value")

    monkeypatch.setattr(pathlib.Path, "read_bytes", unreadable)
    with pytest.raises(SystemExit) as stopped:
        exec(script, {"__name__": "__remote__"})
    assert str(stopped.value) == "dreamapi runtime check failed"


def test_remote_dreamapi_runtime_reads_the_panel_process_as_root(monkeypatch):
    module = load_module()
    seen = []

    def command(client, text, timeout=240):
        seen.append(text)
        return json.dumps(READY_RUNTIME)

    monkeypatch.setattr(module, "command", command)
    assert module.remote_dreamapi_runtime(object()) == READY_RUNTIME
    argv = shlex.split(seen[0])
    assert argv[:3] == ["sudo", "python3", "-c"]
    compile(argv[3], "remote-dreamapi-runtime", "exec")
    assert "'/proc/'+pid+'/environ'" in argv[3] and "split(b'\\0')" in argv[3]
    monkeypatch.setattr(module, "command", lambda *args, **kwargs: "not json")
    with pytest.raises(RuntimeError, match="invalid JSON"):
        module.remote_dreamapi_runtime(object())


def test_release_runtime_gate_accepts_only_a_ready_idle_direct_transport():
    module = load_module()
    assert module.require_dreamapi_release_runtime(dict(READY_RUNTIME), dict(IDLE_DRAINED)) == {
        **READY_RUNTIME, "dreamapi_uncertainty_fence": False}
    for runtime, message in (
        (dict(READY_RUNTIME, dreamapi_connection_mode="workstation"), "cannot be verified"),
        (dict(READY_RUNTIME, dreamapi_connection_mode="invalid"), "cannot be verified"),
        (dict(READY_RUNTIME, dreamapi_configured=False), "not configured"),
        (dict(READY_RUNTIME, dreamapi_endpoint_valid=False), "not configured"),
        (dict(READY_RUNTIME, dreamapi_endpoint_valid=1), "not configured"),
        (dict(READY_RUNTIME, extra=True), "invalid"),
        (None, "invalid"),
    ):
        with pytest.raises(RuntimeError, match=message):
            module.require_dreamapi_release_runtime(runtime, dict(IDLE_DRAINED))
    for drained in (None, {}, dict(IDLE_DRAINED, api_busy=True)):
        with pytest.raises(RuntimeError, match="uncertain"):
            module.require_dreamapi_release_runtime(dict(READY_RUNTIME), drained)


def _fake_public_origin(monkeypatch, module, overrides=None):
    responses = {
        ("GET", "/api/auth/me"): (200, b'{"enabled": true, "authenticated": false}'),
        ("GET", "/api/health"): (401, b""), ("GET", "/api/workflows"): (401, b""),
        ("GET", "/api/jobs"): (401, b""),
        ("GET", "/api/admin/release-drain"): (404, b""), ("POST", "/api/admin/release-drain"): (404, b""),
    }
    responses.update(overrides or {})
    seen = []

    def probe(base, path, method="GET"):
        assert base.rstrip("/") == "https://origin.test"
        seen.append((method, path))
        return responses[(method, path)]

    monkeypatch.setattr(module, "public_probe", probe)
    return seen


def test_public_membership_boundary_requires_login_and_hides_release_drain(monkeypatch):
    module = load_module()
    seen = _fake_public_origin(monkeypatch, module)
    module.verify_public_membership_boundary("https://origin.test/")
    assert seen == [("GET", "/api/auth/me"), ("GET", "/api/health"), ("GET", "/api/workflows"),
                    ("GET", "/api/jobs"), ("GET", "/api/admin/release-drain"),
                    ("POST", "/api/admin/release-drain")]


@pytest.mark.parametrize("request_key,response,message", [
    (("GET", "/api/auth/me"), (200, b'{"enabled": false, "authenticated": false}'), "login is not enforced"),
    (("GET", "/api/auth/me"), (200, b'{"enabled": true, "authenticated": true}'), "login is not enforced"),
    (("GET", "/api/auth/me"), (200, b"<html>"), "login is not enforced"),
    (("GET", "/api/auth/me"), (502, b""), "login is not enforced"),
    (("GET", "/api/jobs"), (200, b"[]"), "not behind the login gate: /api/jobs"),
    (("GET", "/api/health"), (302, b""), "not behind the login gate: /api/health"),
    (("GET", "/api/admin/release-drain"), (401, b""), "release drain endpoint is exposed: GET"),
    # The panel's own answer to an unauthenticated POST when the proxy lets it through.
    (("POST", "/api/admin/release-drain"), (401, b""), "release drain endpoint is exposed: POST"),
])
def test_public_membership_boundary_fails_closed(monkeypatch, request_key, response, message):
    module = load_module()
    _fake_public_origin(monkeypatch, module, {request_key: response})
    with pytest.raises(RuntimeError, match=message):
        module.verify_public_membership_boundary("https://origin.test")


def test_public_probe_reports_status_sends_an_empty_post_and_never_follows_redirects():
    module = load_module()
    posts = []

    class Handler(_QuietHTTPHandler):
        def do_GET(self):
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b'{"error":"login"}'
            self.send_response(401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            posts.append((self.headers.get("Content-Length"), self.rfile.read(length)))
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server, base = _start_http_server(Handler)
    try:
        assert module.public_probe(base, "/api/jobs") == (401, b'{"error":"login"}')
        assert module.public_probe(base, "/moved") == (302, b"")
        assert module.public_probe(base, "/api/admin/release-drain", method="POST") == (404, b"")
        assert posts == [("0", b"")]
        with pytest.raises(ValueError):
            module.public_probe(base, "/api/jobs", method="DELETE")
    finally:
        _stop_http_server(server)


def test_public_probe_kills_a_slow_drip_at_the_wall_clock_deadline():
    module = load_module()

    class Handler(_QuietHTTPHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.03)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server, base = _start_http_server(Handler)
    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="public probe timeout"):
            module.public_probe(base, "/api/auth/me", timeout=0.2)
        assert time.monotonic() - started < 1.5
    finally:
        _stop_http_server(server)


def test_released_config_must_list_every_target_and_uploaded_workflow():
    module = load_module()
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    module.require_release_workflow_names(json.dumps(config).encode())
    for name in (module.TARGET_WORKFLOW_NAMES[0], next(iter(module.UPLOADED_WORKFLOW_NAMES.values()))):
        trimmed = dict(config, workflows=[w for w in config["workflows"] if w.get("name") != name])
        with pytest.raises(RuntimeError, match="missing"):
            module.require_release_workflow_names(json.dumps(trimmed).encode())
    for raw in (b"not json", b"{}", b"[]"):
        with pytest.raises(RuntimeError, match="no workflow list"):
            module.require_release_workflow_names(raw)


def _self_check_fakes(monkeypatch, module, overrides=None):
    """Answer every read-only self-check step; any state-changing helper fails the test."""
    steps = []
    answers = {"service": "active\n", "lock": "free\n", "marker": "null"}
    answers.update(overrides or {})

    def command(client, text, timeout=240):
        if text.startswith("systemctl is-active comfy-panel"):
            steps.append("service")
            return answers["service"]
        if module.RELEASE_LOCK_DIR in text and "test -e" in text:
            steps.append("lock")
            return answers["lock"]
        if module.LIVE_RELEASE_MARKER in text:
            steps.append("marker")
            return answers["marker"]
        raise AssertionError("unexpected remote command: " + text[:80])

    def record(name, result=None):
        def run(*args, **kwargs):
            steps.append(name)
            if isinstance(result, Exception):
                raise result
            return result
        return run

    monkeypatch.setattr(module, "command", command)
    def observe_only(name):
        check = record(name, answers.get(name))

        def run(client, reload=True):
            assert reload is False, name + " must not reload systemd in the self-check"
            return check()
        return run

    monkeypatch.setattr(module, "require_persistent_release_drain_contract", observe_only("drain-contract"))
    monkeypatch.setattr(module, "require_release_start_draining_unset", observe_only("restart-drain"))
    monkeypatch.setattr(module, "wait_for_loopback_live", record(
        "loopback-live", answers.get("loopback-live", {"ok": True, "service": "comfy-panel"})))
    monkeypatch.setattr(module, "remote_dreamapi_runtime", record(
        "dreamapi", answers.get("dreamapi", dict(READY_RUNTIME))))
    monkeypatch.setattr(module, "wait_for_live", record(
        "public-live", answers.get("public-live", {"ok": True, "service": "comfy-panel"})))
    monkeypatch.setattr(module, "verify_public_membership_boundary",
                        record("login-gate", answers.get("login-gate")))
    monkeypatch.setattr(module, "public_probe", record("shell", answers.get("shell", (200, b"shell"))))
    for name in ("set_remote_release_drain", "enable_remote_release_drain", "set_release_start_draining",
                 "acquire_release_lock", "release_release_lock", "isolate_watchdog",
                 "stop_panel_resilient", "write_live_release_marker", "run_release_tests"):
        monkeypatch.setattr(module, name, lambda *args, _name=name, **kwargs: (_ for _ in ()).throw(
            AssertionError(_name + " must not run in the self-check")))
    return steps


def test_remote_self_check_runs_every_release_check_without_changing_state(monkeypatch):
    module = load_module()
    steps = _self_check_fakes(monkeypatch, module)
    report = module.remote_release_self_check(object(), "https://origin.test")
    assert report == {"service": "active", "release_lock": "free", "loopback_live": "comfy-panel",
                      "dreamapi": READY_RUNTIME, "public_live": "comfy-panel", "live_release": None}
    assert steps == ["service", "lock", "drain-contract", "restart-drain", "loopback-live",
                     "dreamapi", "public-live", "login-gate", "shell", "marker"]


@pytest.mark.parametrize("override,step", [
    ({"service": "inactive\n"}, "service"),
    ({"lock": "held\n"}, "release lock"),
    ({"drain-contract": RuntimeError("release drain drop-in mismatch")}, "drain contract"),
    ({"restart-drain": RuntimeError("stale release start-drain drop-in")}, "restart drain"),
    ({"loopback-live": RuntimeError("loopback liveness timeout")}, "loopback live"),
    ({"dreamapi": dict(READY_RUNTIME, dreamapi_connection_mode="workstation")}, "DreamAPI configuration"),
    ({"public-live": RuntimeError("liveness timeout")}, "public live"),
    ({"login-gate": RuntimeError("public release drain endpoint is exposed: POST")}, "login gate"),
    ({"shell": (503, b"")}, "public shell"),
    ({"marker": '{"commit": "not-a-commit"}'}, "live release marker"),
])
def test_remote_self_check_names_the_step_that_fails(monkeypatch, override, step):
    module = load_module()
    _self_check_fakes(monkeypatch, module, override)
    with pytest.raises(RuntimeError, match="remote self-check failed at " + step):
        module.remote_release_self_check(object(), "https://origin.test")


def _exercise_main(monkeypatch, module, self_check_error=None):
    events = []
    monkeypatch.setattr(module, "preflight_decision", lambda *args, **kwargs: {"ready": True})
    monkeypatch.setattr(module, "validate_e2e_manifest", lambda config: [])
    monkeypatch.setattr(module, "require_clean_git", lambda expected_head=None:
                        events.append(("clean", expected_head)) or "a" * 40)

    def self_check(public_base, head=None):
        events.append(("self-check", head))
        if self_check_error is not None:
            raise self_check_error
        return {"live_vs_head": "unknown"}

    monkeypatch.setattr(module, "run_remote_self_check", self_check)
    monkeypatch.setattr(module, "run_release_tests", lambda: events.append("gate"))
    monkeypatch.setattr(module, "release_files", lambda: {})
    monkeypatch.setattr(module, "release_payloads_from_head", lambda files, head: {})
    monkeypatch.setattr(module, "deploy", lambda *args, **kwargs:
                        events.append(("deploy", kwargs.get("release_commit"))))
    return events


def test_execute_runs_the_remote_self_check_before_the_gate_and_records_after(monkeypatch, capsys):
    module = load_module()
    events = _exercise_main(monkeypatch, module)
    assert module.main(["--execute"]) == 0
    assert events == [("clean", None), ("self-check", "a" * 40), "gate", ("clean", "a" * 40),
                      ("deploy", "a" * 40)]
    assert capsys.readouterr().out.rstrip().endswith("REALISM_RELEASE_DEPLOY_OK")


def test_a_failed_self_check_stops_before_the_gate(monkeypatch):
    module = load_module()
    events = _exercise_main(monkeypatch, module, self_check_error=RuntimeError("remote self-check failed at service"))
    with pytest.raises(RuntimeError, match="self-check failed"):
        module.main(["--execute"])
    assert "gate" not in events and "deploy" not in events


def test_check_remote_only_runs_the_read_only_self_check(monkeypatch, capsys):
    module = load_module()
    events = _exercise_main(monkeypatch, module)
    monkeypatch.setattr(module, "preflight_decision", lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("--check-remote must not run the release preflight")))
    assert module.main(["--check-remote"]) == 0
    assert events == [("self-check", None)]
    assert capsys.readouterr().out.rstrip().endswith("REMOTE_SELF_CHECK_OK")


def test_live_release_marker_binds_the_commit_to_every_released_path_and_byte():
    module = load_module()
    files = {Path("a"): module.REMOTE_ROOT + "/a", Path("b"): module.REMOTE_ROOT + "/b"}
    payloads = {Path("a"): b"one", Path("b"): b"two"}
    marker = module.live_release_marker("c" * 40, files, payloads)
    assert set(marker) == {"commit", "released_at", "tool", "files", "payload_sha256"}
    assert marker["commit"] == "c" * 40 and marker["files"] == 2
    same = module.live_release_marker("c" * 40, dict(reversed(list(files.items()))), payloads)
    assert same["payload_sha256"] == marker["payload_sha256"]
    for changed_files, changed_payloads in (
        (files, {**payloads, Path("b"): b"other"}),
        ({**files, Path("b"): module.REMOTE_ROOT + "/c"}, payloads),
    ):
        assert module.live_release_marker("c" * 40, changed_files, changed_payloads)[
            "payload_sha256"] != marker["payload_sha256"]
    with pytest.raises(RuntimeError, match="invalid released commit"):
        module.live_release_marker("HEAD", files, payloads)


def test_live_release_marker_is_written_atomically_and_read_back(monkeypatch, tmp_path):
    import os
    module = load_module()
    target = tmp_path / ".release-current.json"
    monkeypatch.setattr(module, "LIVE_RELEASE_MARKER", str(target))
    scripts = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240: scripts.append(text) or "")
    marker = {"commit": "d" * 40, "files": 1}
    module.write_live_release_marker(object(), marker)
    script = shlex.split(scripts[0])[2]
    assert "'xb'" in script and "os.replace" in script and "os.fsync" in script
    # Windows cannot open a directory for fsync; the rest runs for real.
    real_open, stand_in = os.open, tmp_path / "directory-stand-in"
    stand_in.write_bytes(b"")
    monkeypatch.setattr(os, "open", lambda path, flags, *args: real_open(
        stand_in if Path(path) == tmp_path else path, flags, *args))
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    exec(script, {"__name__": "__remote__"})
    assert json.loads(target.read_text(encoding="utf-8")) == marker
    assert not list(tmp_path.glob(".release-current.json.tmp-*"))

    for raw, expected in (("null", None), (target.read_text(encoding="utf-8"), marker)):
        monkeypatch.setattr(module, "command", lambda client, text, timeout=240, raw=raw: raw)
        assert module.read_live_release_marker(object()) == expected
    for raw in ('{"commit": "HEAD"}', "[]", "not json"):
        monkeypatch.setattr(module, "command", lambda client, text, timeout=240, raw=raw: raw)
        with pytest.raises(RuntimeError, match="live release marker"):
            module.read_live_release_marker(object())


def test_live_release_relation_reports_the_gap_to_head():
    import subprocess
    module = load_module()
    head, parent = subprocess.run(["git", "rev-parse", "HEAD", "HEAD~1"], cwd=ROOT, text=True,
                                  capture_output=True, check=True).stdout.split()
    assert module.live_release_relation({"commit": head}, head) == "live == HEAD"
    behind = subprocess.run(["git", "rev-list", "--count", f"{parent}..{head}"], cwd=ROOT, text=True,
                            capture_output=True, check=True).stdout.strip()
    assert module.live_release_relation({"commit": parent}, head) == (
        f"live {parent[:7]} is {behind} commit(s) behind HEAD")
    assert module.live_release_relation({"commit": head}, parent).startswith("diverged")
    assert module.live_release_relation(None, head).startswith("unknown: no live release marker")
    assert module.live_release_relation({"commit": "f" * 40}, head).startswith("unknown: live commit")


def _fake_paramiko(events, connect_error=None):
    class Client:
        def set_missing_host_key_policy(self, policy):
            events.append(("policy", type(policy).__name__))

        def connect(self, *args, **kwargs):
            events.append(("connect", kwargs.get("pkey") is not None, "password" in kwargs))
            if connect_error is not None:
                raise connect_error

        def get_transport(self):
            return types.SimpleNamespace(is_active=lambda: True,
                                         set_keepalive=lambda interval: events.append("keepalive"))

        def close(self):
            events.append("close")

    return types.SimpleNamespace(
        Ed25519Key=types.SimpleNamespace(from_private_key_file=lambda path: object()),
        MissingHostKeyPolicy=object, SSHException=RuntimeError, SSHClient=Client)


def test_open_release_ssh_pins_the_host_key_and_closes_on_failure(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module.pathlib.Path, "read_text", lambda self, **kwargs:
                        '{"host":"test","port":22,"user":"test"}')
    events = []
    monkeypatch.setitem(sys.modules, "paramiko", _fake_paramiko(events))
    module.open_release_ssh()
    assert events == [("policy", "PinnedSHA256Policy"), ("connect", True, False), "keepalive"]
    events.clear()
    monkeypatch.setitem(sys.modules, "paramiko", _fake_paramiko(events, connect_error=OSError("refused")))
    with pytest.raises(OSError):
        module.open_release_ssh()
    assert events[-1] == "close"


def test_pinned_host_key_policy_accepts_only_the_pinned_fingerprint(monkeypatch):
    import base64
    import hashlib
    module = load_module()
    paramiko = types.SimpleNamespace(MissingHostKeyPolicy=object, SSHException=RuntimeError)
    key = types.SimpleNamespace(asbytes=lambda: b"host-key")
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(b"host-key").digest()).decode().rstrip("=")
    policy = module.pinned_host_key_policy(paramiko)
    with pytest.raises(RuntimeError, match="host key mismatch"):
        policy.missing_host_key(object(), "server", key)
    monkeypatch.setattr(module, "SSH_HOST_KEY_SHA256", fingerprint)
    policy.missing_host_key(object(), "server", key)


@pytest.mark.parametrize("check", ["require_persistent_release_drain_contract",
                                   "require_release_start_draining_unset"])
def test_drain_checks_reload_systemd_only_when_releasing(monkeypatch, check):
    module = load_module()
    scripts = []
    monkeypatch.setattr(module, "command", lambda client, text, timeout=240: scripts.append(text) or "")
    getattr(module, check)(object())
    getattr(module, check)(object(), reload=False)
    releasing, observing = (shlex.split(text)[3] for text in scripts)
    assert "daemon-reload" in releasing and "NeedDaemonReload" not in releasing
    assert "daemon-reload" not in observing and "show('NeedDaemonReload')=='yes'" in observing
    assert "DAEMON_RELOAD" not in releasing + observing and "OBSERVE_ONLY" not in releasing + observing
    for script in (releasing, observing):
        compile(script, check, "exec")


def _exercise_completed_deploy(monkeypatch, tmp_path, marker_error=None):
    module = load_module()
    local = tmp_path / "payload"
    remote = module.REMOTE_ROOT + "/payload"
    events = []

    class Reader:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return b"new"

    class FakeSFTP:
        def posix_rename(self, source, destination):
            events.append("swap")

        def open(self, path, mode):
            return Reader()

        def close(self):
            events.append("sftp-close")

    class FakeClient:
        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, *args, **kwargs):
            events.append("connect")

        def get_transport(self):
            return types.SimpleNamespace(is_active=lambda: True, set_keepalive=lambda interval: None)

        def open_sftp(self):
            return FakeSFTP()

        def close(self):
            events.append("client-close")

    monkeypatch.setitem(sys.modules, "paramiko", types.SimpleNamespace(
        Ed25519Key=types.SimpleNamespace(from_private_key_file=lambda path: object()),
        MissingHostKeyPolicy=object, SSHException=RuntimeError, SSHClient=FakeClient))
    monkeypatch.setattr(module.pathlib.Path, "read_text", lambda self, **kwargs:
                        '{"host":"test","port":22,"user":"test"}')
    quiet = lambda *args, **kwargs: None
    for name in ("require_persistent_release_drain_contract", "require_release_start_draining_unset",
                 "stage_file_resilient", "fsync_remote_file", "finalize_swapped_files", "install_watchdog_units",
                 "require_drained_idle", "verify_public_app_shell_release",
                 "verify_public_membership_boundary", "require_release_workflow_names"):
        monkeypatch.setattr(module, name, quiet)
    monkeypatch.setattr(module, "acquire_release_lock", lambda *args: events.append("lock"))
    monkeypatch.setattr(module, "release_release_lock", lambda *args: events.append("unlock"))
    monkeypatch.setattr(module, "capture_watchdog_state", lambda *args: {key: None for key in module.WATCHDOG_STATE_KEYS})
    files = {local: remote, module.BASE / "config.json": module.REMOTE_ROOT + "/config.json"}
    monkeypatch.setattr(module, "backup_release", lambda *args: {
        path: {"exists": True, "sha256": "a" * 64, "mode": 0o644} for path in files.values()})
    monkeypatch.setattr(module, "write_transaction_phase", lambda client, tx, phase: events.append(phase))
    monkeypatch.setattr(module, "set_release_start_draining", lambda client, enabled: None)
    monkeypatch.setattr(module, "enable_remote_release_drain", lambda *args: None)
    monkeypatch.setattr(module, "set_remote_release_drain", lambda client, enabled: events.append(
        "drain-on" if enabled else "drain-off"))
    monkeypatch.setattr(module, "isolate_watchdog", quiet)
    monkeypatch.setattr(module, "wait_for_remote_release_drain", lambda *args: dict(IDLE_DRAINED))
    monkeypatch.setattr(module, "wait_for_live", lambda *args, **kwargs: {"ok": True})
    monkeypatch.setattr(module, "remote_dreamapi_runtime", lambda *args: dict(READY_RUNTIME))
    monkeypatch.setattr(module, "cleanup_release_transaction", lambda *args: events.append("cleanup"))

    def marker(client, record):
        events.append(("marker", record["commit"]))
        if marker_error is not None:
            raise marker_error

    monkeypatch.setattr(module, "write_live_release_marker", marker)
    monkeypatch.setattr(module, "remote_release_digests", lambda client, remotes: {
        remote: hashlib.sha256(b"new").hexdigest() for remote in remotes})
    monkeypatch.setattr(module, "command", lambda client, text, **kwargs: "")
    module.deploy(files, {path: b"new" for path in files}, public_base="https://origin.test",
                  release_commit="e" * 40)
    return events


def test_completed_release_records_the_live_commit_before_unlocking(monkeypatch, tmp_path, capsys):
    events = _exercise_completed_deploy(monkeypatch, tmp_path)
    assert events.index("committed") < events.index(("marker", "e" * 40)) < events.index("unlock")
    assert "LIVE_RELEASE_MARKER " + "e" * 40 in capsys.readouterr().out


def test_a_failed_marker_write_does_not_undo_a_verified_release(monkeypatch, tmp_path, capsys):
    events = _exercise_completed_deploy(monkeypatch, tmp_path, marker_error=RuntimeError("disk full"))
    assert "unlock" in events and "rolling-back" not in events
    assert "LIVE_RELEASE_MARKER_FAILED disk full" in capsys.readouterr().out


def _exercise_staging_disconnect(monkeypatch, tmp_path, *, changed_owner=False,
                                 reconnect_error=None, wrong_host_key=False):
    """Lose the first transport during an actual staging write, before any swap."""
    module = load_module()
    # Exercise the existing fail-closed cleanup once the global stage-only
    # recovery budget is exhausted. Separate tests cover guarded recovery.
    monkeypatch.setattr(module, "MAX_STAGING_DISCONNECT_RECONNECTS", 0)
    events, clients, credential_reads = [], [], []
    identity = object()
    credentials = {"host": "fixture-host", "port": 2244, "user": "fixture-user"}
    transaction = module.new_release_transaction()
    owner = "another-release" if changed_owner else transaction["id"]

    class SFTP:
        def __init__(self, client):
            self.client = client

        def get_channel(self):
            return types.SimpleNamespace(closed=not self.client.active)

        def open(self, path, mode):
            events.append(("stage-write", path, mode))
            self.client.active = False
            raise OSError("Socket is closed")

        def close(self):
            events.append("sftp-close")

    class Client:
        def __init__(self):
            self.active = True
            self.index = len(clients)
            clients.append(self)

        def set_missing_host_key_policy(self, policy):
            self.policy = policy
            events.append(("policy", self.index, type(policy).__name__))

        def connect(self, *args, **kwargs):
            events.append(("connect", self.index, args, kwargs))
            if self.index and reconnect_error is not None:
                raise reconnect_error
            if self.index and wrong_host_key:
                self.policy.missing_host_key(self, "fixture-host", types.SimpleNamespace(
                    asbytes=lambda: b"untrusted-host-key"))

        def get_transport(self):
            return types.SimpleNamespace(is_active=lambda: self.active,
                set_keepalive=lambda seconds: events.append(("keepalive", self.index, seconds)))

        def open_sftp(self):
            events.append(("sftp", self.index))
            return SFTP(self)

        def close(self):
            self.active = False
            events.append(("close", self.index))

    monkeypatch.setitem(sys.modules, "paramiko", types.SimpleNamespace(
        Ed25519Key=types.SimpleNamespace(from_private_key_file=lambda path: identity),
        MissingHostKeyPolicy=object, SSHException=RuntimeError, SSHClient=Client))
    monkeypatch.setattr(module.pathlib.Path, "read_text", lambda self, **kwargs:
        credential_reads.append(str(self)) or json.dumps(credentials))
    monkeypatch.setattr(module, "new_release_transaction", lambda: transaction)
    monkeypatch.setattr(module, "acquire_release_lock", lambda *args: events.append("lock"))
    monkeypatch.setattr(module, "capture_watchdog_state", lambda *args: {})
    for name in ("require_persistent_release_drain_contract", "require_release_start_draining_unset"):
        monkeypatch.setattr(module, name, lambda *args: None)
    for name in ("backup_release", "set_release_start_draining", "enable_remote_release_drain",
                 "isolate_watchdog", "rollback_release", "write_live_release_marker"):
        monkeypatch.setattr(module, name, lambda *args, _name=name, **kwargs:
            pytest.fail(_name + " must not run after a staging disconnect"))

    def command(client, text, **kwargs):
        if not client.active:
            events.append("closed-command")
            raise OSError("SSH session not active")
        if "rm -rf" in text:
            # Exercise the production unlock function. It must check the exact
            # owner before its only destructive command, even on a new client.
            assert text.index('test "$(cat ') < text.index("rm -rf")
            assert shlex.quote(transaction["id"]) in text
            events.append("owner-check")
            if owner != transaction["id"]:
                raise RuntimeError("remote command failed (1): owner changed")
            events.append("unlock")
        return ""

    monkeypatch.setattr(module, "command", command)
    monkeypatch.setattr(module.time, "sleep", lambda seconds: pytest.fail("closed connection must not retry"))
    path = tmp_path / "payload"
    with pytest.raises(RuntimeError, match="upload aborted before live file replacement") as failure:
        module.deploy({path: module.REMOTE_ROOT + "/payload"}, {path: b"reviewed bytes"})
    assert len(credential_reads) == 1
    return module, events, clients, failure.value, credentials, identity


def test_staging_disconnect_reconnects_only_to_unlock_its_owned_transaction(monkeypatch, tmp_path):
    module, events, clients, failure, credentials, identity = _exercise_staging_disconnect(monkeypatch, tmp_path)
    assert len(clients) == 2
    connects = [item for item in events if isinstance(item, tuple) and item[0] == "connect"]
    assert len(connects) == 2 and connects[0][2:] == connects[1][2:]
    args, kwargs = connects[1][2:]
    assert args == (credentials["host"],)
    assert kwargs == {"port": 2244, "username": "fixture-user", "pkey": identity,
                      "timeout": 30, "allow_agent": False, "look_for_keys": False}
    assert ("policy", 1, "PinnedSHA256Policy") in events
    assert ("keepalive", 1, module.SSH_KEEPALIVE_INTERVAL) in events
    assert events.count("owner-check") == events.count("unlock") == 1
    assert [e for e in events if isinstance(e, tuple) and e[0] == "sftp"] == [("sftp", 0)]
    assert events.index("unlock") < events.index(("close", 1))
    assert all(not client.active for client in clients)
    assert isinstance(failure.__cause__, OSError)


def test_staging_cleanup_never_removes_a_lock_with_a_changed_owner(monkeypatch, tmp_path):
    _, events, clients, failure, _, _ = _exercise_staging_disconnect(monkeypatch, tmp_path, changed_owner=True)
    assert len(clients) == 2 and "owner-check" in events and "unlock" not in events
    assert any("owner changed" in note for note in failure.__notes__)
    assert all(not client.active for client in clients)


@pytest.mark.parametrize("wrong_host_key", [False, True])
def test_failed_cleanup_reconnect_preserves_the_primary_error_and_lock(monkeypatch, tmp_path, wrong_host_key):
    _, events, clients, failure, _, _ = _exercise_staging_disconnect(
        monkeypatch, tmp_path, wrong_host_key=wrong_host_key,
        reconnect_error=None if wrong_host_key else OSError("network unavailable"))
    assert len(clients) == 2 and "owner-check" not in events and "unlock" not in events
    expected = "host key mismatch" if wrong_host_key else "network unavailable"
    assert any(expected in note for note in failure.__notes__)
    assert all(not client.active for client in clients)


@pytest.mark.parametrize("owner_rejected", [False, True])
def test_cleanup_connection_close_cannot_hide_an_owner_rejection(monkeypatch, owner_rejected):
    module = load_module()
    owner_error = RuntimeError("owner changed")
    close_error = OSError("cleanup close failed")
    events = []

    def unlock(client, transaction):
        events.append("owner-check")
        if owner_rejected:
            raise owner_error

    def close():
        events.append("close")
        raise close_error

    client = types.SimpleNamespace(close=close)
    monkeypatch.setattr(module, "connect_release_ssh", lambda *args: client)
    monkeypatch.setattr(module, "release_release_lock", unlock)
    with pytest.raises(Exception) as failure:
        module.release_lock_after_disconnect({"id": "fixture-release"}, {}, object())
    assert events == ["owner-check", "close"]
    assert failure.value is (owner_error if owner_rejected else close_error)
    if owner_rejected:
        assert any("cleanup SSH connection close failed: cleanup close failed" in note
                   for note in failure.value.__notes__)


@pytest.mark.parametrize("dirty", [
    None, "owner", "lock-entry", "phase", "manifest.json", "manifest.sha256",
    "phase.tmp-unfinished", "bootstrap-drain-state.json", "completed", "backup-file", "backup-dir", "walk-denied",
])
def test_staging_reconnect_requires_exact_owner_and_an_unprepared_transaction(monkeypatch, tmp_path, dirty):
    import contextlib
    import io
    module = load_module()
    remote = tmp_path / "panel"
    monkeypatch.setattr(module, "REMOTE_ROOT", remote.as_posix())
    monkeypatch.setattr(module, "RELEASE_TRANSACTIONS_DIR", (remote / ".release-transactions").as_posix())
    monkeypatch.setattr(module, "RELEASE_LOCK_DIR", (remote / ".release.lock").as_posix())
    tx = module.new_release_transaction()
    lock = Path(module.RELEASE_LOCK_DIR)
    lock.mkdir(parents=True)
    (lock / "owner").write_bytes((tx["id"] + "\n").encode())
    Path(tx["stage_root"]).mkdir(parents=True)
    Path(tx["backup_root"]).mkdir()
    (Path(tx["stage_root"]) / "partial").write_bytes(b"possibly unfinished stage bytes")
    if dirty == "owner":
        (lock / "owner").write_text("another-owner\n")
    elif dirty == "lock-entry":
        (lock / "extra").touch()
    elif dirty == "backup-file":
        (Path(tx["backup_root"]) / ".hidden").touch()
    elif dirty == "backup-dir":
        (Path(tx["backup_root"]) / "empty").mkdir()
    elif dirty and dirty != "walk-denied":
        (Path(tx["root"]) / dirty).touch()

    def command(client, text):
        args = shlex.split(text)
        assert args[:2] == ["python3", "-c"]
        output = io.StringIO()
        with contextlib.redirect_stdout(output), monkeypatch.context() as patch:
            if dirty == "walk-denied":
                import os

                def denied_walk(path, onerror=None):
                    if onerror:
                        onerror(PermissionError("stage directory is unreadable"))
                    return iter(())

                patch.setattr(os, "walk", denied_walk)
            exec(compile(args[2], "<staging-guard>", "exec"), {})
        return output.getvalue()

    monkeypatch.setattr(module, "command", command)
    if dirty:
        with pytest.raises(PermissionError if dirty == "walk-denied" else RuntimeError):
            module.require_unprepared_staging_transaction(object(), tx)
    else:
        module.require_unprepared_staging_transaction(object(), tx)


@pytest.mark.parametrize("changed", ["id", "root", "stage_root", "backup_root", "manifest", "manifest_sha256"])
def test_staging_reconnect_rejects_mismatched_transaction_paths_before_contact(monkeypatch, changed):
    module = load_module()
    tx = module.new_release_transaction()
    tx[changed] += "-changed"
    monkeypatch.setattr(module, "command", lambda *args: pytest.fail("invalid transaction contacted server"))
    with pytest.raises(ValueError, match="staging transaction"):
        module.require_unprepared_staging_transaction(object(), tx)


@pytest.mark.parametrize("service", ["active", "inactive", "activating", ""])
def test_staging_reconnect_rechecks_owner_contract_and_live_without_mutation(monkeypatch, service):
    module = load_module()
    events = []
    monkeypatch.setattr(module, "require_unprepared_staging_transaction", lambda *args: events.append("owner"))
    monkeypatch.setattr(module, "require_persistent_release_drain_contract",
                        lambda client, reload: events.append(("persistent", reload)))
    monkeypatch.setattr(module, "require_release_start_draining_unset",
                        lambda client, reload: events.append(("restart", reload)))
    monkeypatch.setattr(module, "command", lambda client, text: events.append(text) or service)
    monkeypatch.setattr(module, "wait_for_loopback_live", lambda *args, **kwargs: events.append("live"))
    if service == "active":
        module.require_staging_reconnect_safe(object(), {})
        assert events == ["owner", ("persistent", False), ("restart", False),
                          "systemctl is-active comfy-panel || true", "live", "owner"]
    else:
        with pytest.raises(RuntimeError, match="remain active"):
            module.require_staging_reconnect_safe(object(), {})
        assert events[-1] == "systemctl is-active comfy-panel || true"


@pytest.mark.parametrize("failure_at", [None, "connect", "guard", "sftp", "dead-channel", "old-sftp-close", "old-client-close"])
def test_replacement_staging_handles_are_installed_only_after_complete_setup(monkeypatch, failure_at):
    module = load_module()
    events = []
    error = OSError("replacement failed at " + str(failure_at))
    creds, key, tx = {}, object(), module.new_release_transaction()

    class Handle:
        def __init__(self, name):
            self.name = name

        def close(self):
            events.append(self.name + "-close")
            if failure_at == self.name + "-close":
                raise error

    old, old_sftp, new, new_sftp = (Handle(name) for name in ("old-client", "old-sftp", "new-client", "new-sftp"))

    def connect(credentials, identity):
        assert credentials is creds and identity is key
        events.append("connect")
        if failure_at == "connect":
            raise error
        return new

    def guard(client, transaction):
        assert client is new and transaction is tx
        events.append("guard")
        if failure_at == "guard":
            raise error

    def open_sftp():
        events.append("sftp")
        if failure_at == "sftp":
            raise error
        return new_sftp

    new.open_sftp = open_sftp
    monkeypatch.setattr(module, "connect_release_ssh", connect)
    monkeypatch.setattr(module, "require_staging_reconnect_safe", guard)
    monkeypatch.setattr(module, "staging_connection_active", lambda *args: failure_at != "dead-channel")
    if failure_at:
        with pytest.raises(Exception) as failure:
            module.replace_staging_connection(old, old_sftp, tx, creds, key)
        assert failure.value is error or failure_at == "dead-channel"
        if failure_at != "connect":
            assert events[-1] == "new-client-close"
        if failure_at not in ("connect", "guard", "sftp"):
            assert "new-sftp-close" in events
        if failure_at not in ("old-sftp-close", "old-client-close"):
            assert not any(event.startswith("old-") for event in events)
    else:
        assert module.replace_staging_connection(old, old_sftp, tx, creds, key) == (new, new_sftp)
        assert events == ["connect", "guard", "sftp", "old-sftp-close", "old-client-close"]


def _exercise_staging_recovery(monkeypatch, tmp_path, *, failures=(), recovery_error=None,
                               active_error=False, count=3, bootstrap=False, budget=2, expected_type=RuntimeError):
    """Run the actual deployment loop up to backup, never reaching live actions."""
    module = load_module()
    events, clients, payload_attempts = [], [], []
    marker = RuntimeError("backup boundary reached")
    stage_error = RuntimeError("stage upload aborted")
    original = OSError("original socket lost")
    stage_error.__cause__ = original

    class SFTP:
        def __init__(self, client):
            self.client = client

        def get_channel(self):
            return types.SimpleNamespace(closed=not self.client.active)

        def close(self):
            events.append(("sftp-close", self.client.index))

    class Client:
        def __init__(self):
            self.index = len(clients)
            self.active = True
            clients.append(self)

        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, *args, **kwargs):
            events.append(("connect", self.index))

        def get_transport(self):
            return types.SimpleNamespace(is_active=lambda: self.active, set_keepalive=lambda seconds: None)

        def open_sftp(self):
            return SFTP(self)

        def close(self):
            self.active = False
            events.append(("client-close", self.index))

    monkeypatch.setitem(sys.modules, "paramiko", types.SimpleNamespace(
        Ed25519Key=types.SimpleNamespace(from_private_key_file=lambda path: object()),
        MissingHostKeyPolicy=object, SSHException=RuntimeError, SSHClient=Client))
    monkeypatch.setattr(module.pathlib.Path, "read_text", lambda *args, **kwargs:
                        '{"host":"test","port":22,"user":"test"}')
    for name in ("require_public_idle", "require_persistent_release_drain_contract", "require_release_start_draining_unset",
                 "require_bootstrap_drain_contract_absent", "require_bootstrap_fence_capability_absent",
                 "snapshot_bootstrap_drain_contract", "release_lock_after_disconnect"):
        monkeypatch.setattr(module, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "capture_watchdog_state", lambda *args: {})
    monkeypatch.setattr(module, "acquire_release_lock", lambda *args: events.append("lock"))
    monkeypatch.setattr(module, "release_release_lock", lambda client, tx: events.append(("unlock", client.index)))
    monkeypatch.setattr(module, "command", lambda *args, **kwargs: "")
    monkeypatch.setattr(module, "MAX_STAGING_DISCONNECT_RECONNECTS", budget)

    def stage(client, sftp, local, remote, tx, data):
        attempt = len(payload_attempts)
        payload_attempts.append((local, data, client.index))
        events.append(("stage", local.name, client.index))
        if attempt in failures:
            client.active = active_error
            raise stage_error

    def replace(client, sftp, tx, credentials, key):
        events.append(("replace", client.index))
        if recovery_error:
            raise recovery_error
        replacement = Client()
        sftp.close()
        client.close()
        return replacement, replacement.open_sftp()

    def backup(*args):
        events.append("backup")
        raise marker

    monkeypatch.setattr(module, "stage_file_resilient", stage)
    monkeypatch.setattr(module, "replace_staging_connection", replace)
    monkeypatch.setattr(module, "backup_release", backup)
    for name in ("set_release_start_draining", "enable_remote_release_drain", "isolate_watchdog", "rollback_release"):
        monkeypatch.setattr(module, name, lambda *args, _name=name, **kwargs: pytest.fail(_name + " replayed"))
    files = {tmp_path / f"payload-{i}": module.REMOTE_ROOT + f"/payload-{i}" for i in range(count)}
    with pytest.raises(expected_type) as failure:
        module.deploy(files, {local: b"immutable:" + local.name.encode() for local in files},
                      bootstrap_drain_contract=bootstrap)
    assert all(not client.active for client in clients)
    return module, events, payload_attempts, failure.value, stage_error, marker


def test_staging_disconnect_replays_only_the_current_immutable_file(monkeypatch, tmp_path):
    _, events, attempts, failure, _, marker = _exercise_staging_recovery(monkeypatch, tmp_path, failures=(1,))
    assert failure is marker
    assert [(p.name, i) for p, data, i in attempts] == [
        ("payload-0", 0), ("payload-1", 0), ("payload-1", 1), ("payload-2", 1)]
    assert attempts[1][1] == attempts[2][1]
    assert events.count(("replace", 0)) == 1 and events[-2] == ("unlock", 1)


@pytest.mark.parametrize("mode", ["exhausted", "failed-guard", "active-error", "bootstrap"])
def test_staging_recovery_refusal_preserves_original_failure_and_never_backs_up(monkeypatch, tmp_path, mode):
    kwargs = {"failures": (0, 1, 2)}
    if mode == "failed-guard":
        kwargs["recovery_error"] = RuntimeError("owner or preparation changed")
    elif mode == "active-error":
        kwargs["active_error"] = True
    elif mode == "bootstrap":
        kwargs["bootstrap"] = True
    _, events, attempts, failure, stage_error, _ = _exercise_staging_recovery(monkeypatch, tmp_path, **kwargs)
    assert failure is stage_error and isinstance(failure.__cause__, OSError)
    assert "backup" not in events
    replacements = [event for event in events if isinstance(event, tuple) and event[0] == "replace"]
    assert len(replacements) == (2 if mode == "exhausted" else 1 if mode == "failed-guard" else 0)
    if mode == "exhausted":
        assert any("reconnect limit" in note for note in failure.__notes__)
    elif mode == "failed-guard":
        assert any("owner or preparation changed" in note for note in failure.__notes__)
        assert ("unlock", 0) in events  # The original handles were not replaced.


def test_staging_rotates_only_at_verified_boundaries_and_before_backup(monkeypatch, tmp_path):
    _, events, attempts, failure, _, marker = _exercise_staging_recovery(monkeypatch, tmp_path, count=83)
    assert failure is marker and len(attempts) == 83
    for number in (40, 80, 83):
        at = next(i for i, event in enumerate(events) if event == ("stage", f"payload-{number - 1}", (number - 1) // 40))
        assert events[at + 1][0] == "replace"
    assert events.index("backup") > max(i for i, event in enumerate(events)
                                        if isinstance(event, tuple) and event[0] == "replace")


def test_staging_recovery_cancellation_is_not_replaced_by_the_upload_error(monkeypatch, tmp_path):
    cancellation = KeyboardInterrupt("cancel staging")
    _, events, _, failure, _, _ = _exercise_staging_recovery(
        monkeypatch, tmp_path, failures=(0,), recovery_error=cancellation, expected_type=KeyboardInterrupt)
    assert failure is cancellation and "backup" not in events
    assert ("unlock", 0) in events

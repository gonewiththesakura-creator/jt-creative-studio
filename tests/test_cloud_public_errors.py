import json

import pytest

from test_server_review_regressions import panel


@pytest.mark.parametrize("error", [
    "RH submit rejected: " + json.dumps({
        "taskId": "", "status": "", "errorCode": "605",
        "errorMessage": "Your balance is insufficient. Please top up your account. | 您的账户余额不足，请充值。",
        "clientId": "private-account-id",
    }, ensure_ascii=False),
    "RH AI App submit rejected: " + json.dumps({
        "taskId": "", "status": "", "errorCode": "605",
        "errorMessage": "private upstream message https://private.example/api token=private-token",
    }),
    "RH submission rejected: code=605",
])
def test_cloud_balance_rejection_has_a_fixed_public_explanation(panel, error):
    public = panel.public_job_error({
        "id": "200f7525c662", "generation_backend": "cloud",
        "status": "error", "provider_status": "SUBMITTING", "error": error,
    })
    assert "余额不足" in public
    assert "200f7525c662" in public
    for private in ("RH", "RunningHub", "private", "https://", "605", "errorCode"):
        assert private not in public


def test_later_stage_balance_rejection_does_not_deny_the_existing_task(panel):
    public = panel.public_job_error({
        "id": "fixture", "generation_backend": "cloud", "rh_task_id": "private-task",
        "error": "RH submission rejected: code=605",
    })
    assert "余额不足" in public
    assert "后续提交失败" in public
    assert "任务未提交" not in public
    assert "private-task" not in public


@pytest.mark.parametrize("error", [
    'RH submit rejected: {"errorCode": "1605", "errorMessage": "private unknown"}',
    'RH submit rejected for taskId private-task: {"errorCode": "605"}',
    'RH submit rejected: {"errorCode": "605", "status": "QUEUED"}',
    "RH query failed: private unrelated message 605",
])
def test_other_cloud_errors_do_not_claim_an_unsubmitted_balance_rejection(panel, error):
    public = panel.public_job_error({
        "id": "fixture", "generation_backend": "cloud", "error": error,
    })
    assert "任务未提交" not in public
    assert "private" not in public


@pytest.mark.parametrize('prefix', ['RH submit rejected: ', 'RH AI App submit rejected: '])
@pytest.mark.parametrize('code', ['380', '460', '461'])
@pytest.mark.parametrize('known_task', [False, True])
def test_unknown_cloud_rejection_explains_uncertainty_without_guessing_the_cause(
        panel, prefix, code, known_task):
    job = {
        'id': 'fixture', 'generation_backend': 'cloud', 'status': 'error',
        'error': prefix + json.dumps({
            'taskId': '', 'status': '', 'errorCode': code,
            'errorMessage': 'private message https://private.example token=private-token',
        }),
    }
    if known_task:
        job['rh_task_id'] = 'private-provider-task'
    public = panel.public_job_error(job)
    assert '尚未确认' in public and '核对' in public and '勿连续重试' in public
    assert 'fixture' in public
    for misleading in ('余额不足', '任务未提交', '自动退', '自动重试'):
        assert misleading not in public
    for private in ('private', 'https://', 'token=', 'errorCode', code):
        assert private not in public


def test_cloud_transport_uncertainty_explains_duplicate_charge_protection(panel):
    public = panel.public_job_error({
        'id': 'fixture', 'generation_backend': 'cloud',
        'error': 'RH submit outcome unknown after transport failure; not retried '
                 'to avoid duplicate charge: private-token',
    })
    assert '尚未确认' in public and '勿连续重试' in public
    assert 'private' not in public


@pytest.mark.parametrize('error', [
    'RH submit rejected for taskId private-task: {"errorCode": "TIMEOUT"}',
    'RH submit rejected: ' + json.dumps({'errorMessage': 'private-token' * 100})[:600],
    'RH AI App submit rejected: ' + json.dumps({'errorCode': '605', 'errorMessage': 'private' * 200})[:600],
])
def test_incomplete_or_accepted_submit_errors_keep_uncertainty_guidance(panel, error):
    public = panel.public_job_error({'id': 'fixture', 'generation_backend': 'cloud', 'error': error})
    assert '尚未确认' in public and '勿连续重试' in public
    assert 'private' not in public and '任务未提交' not in public and '余额不足' not in public

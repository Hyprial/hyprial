import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[4]
SPEC = importlib.util.spec_from_file_location('architecture_review', ROOT / 'scripts/ci/architecture_review.py')
assert SPEC and SPEC.loader
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)
SHA = 'a' * 40


def test_explanation_is_from_author_for_reviewed_head_only():
    body = f'/architecture-review accept {SHA}\nThis PR must reuse the old format.'
    assert review.explanation(body, SHA, author=2, commenter=2, state='failure', awaiting=True)
    for changes in ({'author': 4}, {'state': 'error'}, {'awaiting': False}):
        inputs = dict(author=2, commenter=2, state='failure', awaiting=True) | changes
        with pytest.raises(ValueError):
            review.explanation(body, SHA, **inputs)
    for bad in (body.replace(SHA, 'b' * 40), body.splitlines()[0]):
        with pytest.raises(ValueError):
            review.explanation(bad, SHA, author=2, commenter=2, state='failure', awaiting=True)


def test_complete_patch_required():
    file = dict(filename='src/a.py', status='modified', additions=1, deletions=1, patch='@@ -1 +1 @@\n-old\n+new')
    assert '+new' in review.checked_patch(file)
    for bad in (file | {'additions': 2}, file | {'patch': None}):
        with pytest.raises(ValueError):
            review.checked_patch(bad)


def test_model_cannot_pass_truncated_or_inconsistent_output():
    valid = {'status': 'aligned', 'summary': 'Local refactor.', 'findings': []}
    assert review.validate(valid, 'stop') == valid
    for data, finish in ((valid, 'length'), (valid | {'status': 'new-decision'}, 'stop'),
                         (valid | {'findings': ['hidden dependency']}, 'stop')):
        with pytest.raises(ValueError):
            review.validate(data, finish)


def test_workflow_never_executes_the_pr_or_uses_its_workflow_artifacts():
    import yaml

    workflow = yaml.safe_load((ROOT / '.github/workflows/architecture-review.yml').read_text())
    events = workflow.get('on', workflow.get(True))
    assert set(events) == {'workflow_run', 'issue_comment', 'workflow_dispatch'}
    assert events['workflow_run'] == {'workflows': ['gate'], 'types': ['requested']}
    job = workflow['jobs']['evaluate']
    assert job['permissions'] == {'contents': 'read', 'pull-requests': 'read', 'statuses': 'write'}
    checkout, setup, execute = job['steps']
    assert checkout['with'] == {'ref': '${{ github.sha }}', 'persist-credentials': False}
    assert setup['with']['enable-cache'] is False
    assert execute['env']['DEEPSEEK_API_KEY'] == (
        "${{ github.event_name != 'issue_comment' && "
        "secrets[format('{0}_DEEPSEEK_API_KEY', github.repository_owner)] || '' }}"
    )
    assert execute['run'] == 'uv run --no-project --python 3.12 python -I scripts/ci/architecture_review.py'


@pytest.mark.parametrize(('status', 'expected'), [('aligned', 'success'), ('new-decision', 'failure'), ('split-required', 'failure'), ('unavailable', 'error')])
def test_review_publishes_to_head_and_only_architecture_findings_are_waivable(monkeypatch, tmp_path, capsys, status, expected):
    import json

    pull = {'state': 'open', 'base': {'ref': 'dev', 'sha': 'b' * 40}, 'head': {'sha': SHA}, 'number': 1}
    event = tmp_path / 'event'
    event.write_text(json.dumps({'inputs': {'pr': '1'}}))
    for key, value in {'GITHUB_EVENT_PATH': str(event), 'GITHUB_STEP_SUMMARY': str(tmp_path / 'summary'),
                       'GITHUB_REPOSITORY': 'example/demo', 'GITHUB_RUN_ID': '123'}.items():
        monkeypatch.setenv(key, value)
    posted = []

    def api(path, **kwargs):
        if path == 'pulls/1':
            return pull
        assert path == 'statuses/' + SHA
        posted.append(kwargs['data'])

    def report(_, __):
        if status == 'unavailable':
            raise ValueError('unavailable')
        return {'status': status, 'summary': 'example', 'findings': [] if status == 'aligned' else ['src/a.py:1 example']}

    monkeypatch.setattr(review, 'api', api)
    monkeypatch.setattr(review, 'changed_files', lambda _: [{'filename': 'src/mobe/core/app/a.py'}])
    monkeypatch.setattr(review, 'report_for', report)
    if status == 'unavailable':
        with pytest.raises(ValueError):
            review.main()
    else:
        assert review.main() == int(status != 'aligned')
    assert [p['state'] for p in posted] == ['pending', expected]
    assert posted[-1]['description'].endswith('explanation requested') == (status == 'new-decision')
    if status != 'unavailable':
        logged = capsys.readouterr().out
        assert (tmp_path / 'summary').read_text() in logged
        assert ('src/a.py:1 example' in logged) == (status != 'aligned')


@pytest.mark.parametrize(('paths', 'expected'), [
    (['docs/x.md', 'tests/a/test_b.py', '.github/workflows/gate.yml'], False),
    (['scripts/ci/x.py', 'src/mobe/core/app/a.py'], True),
    ([('src/mobe/old.py', 'src/elsewhere.py')], True),
])
def test_only_product_source_changes_need_review(paths, expected):
    files = [{'filename': p} if isinstance(p, str) else {'previous_filename': p[0], 'filename': p[1]} for p in paths]
    assert review.touches_product(files) is expected


def test_pr_without_product_change_passes_without_calling_the_model(monkeypatch, tmp_path):
    import json

    pull = {'state': 'open', 'base': {'ref': 'dev', 'sha': 'b' * 40}, 'head': {'sha': SHA}, 'number': 1}
    event = tmp_path / 'event'
    event.write_text(json.dumps({'inputs': {'pr': '1'}}))
    for key, value in {'GITHUB_EVENT_PATH': str(event), 'GITHUB_STEP_SUMMARY': str(tmp_path / 'summary'),
                       'GITHUB_REPOSITORY': 'example/demo', 'GITHUB_RUN_ID': '123'}.items():
        monkeypatch.setenv(key, value)
    posted = []

    def api(path, **kwargs):
        if path == 'pulls/1':
            return pull
        assert path == 'statuses/' + SHA
        posted.append(kwargs['data'])

    def no_model(*_):
        raise AssertionError('model must not be called')

    monkeypatch.setattr(review, 'api', api)
    monkeypatch.setattr(review, 'changed_files', lambda _: [{'filename': 'tests/a/test_b.py'}])
    monkeypatch.setattr(review, 'report_for', no_model)
    assert review.main() == 0
    assert [p['state'] for p in posted] == ['success']
    assert 'review not needed' in posted[0]['description']


def test_missing_key_reports_the_workflow_environment_variable(monkeypatch):
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    with pytest.raises(ValueError, match=r'^DEEPSEEK_API_KEY is unavailable to this repository$'):
        review.ask('', '')


def _choice(content, finish='stop'):
    return {'finish_reason': finish, 'message': {'content': content}}


def test_empty_or_unfinished_model_output_is_reported_precisely():
    import json

    valid = {'status': 'aligned', 'summary': 'Local refactor.', 'findings': []}
    assert review.parse(_choice(json.dumps(valid))) == valid
    for content in ('', '   ', None):
        with pytest.raises(review.EmptyOutput):
            review.parse(_choice(content))
    with pytest.raises(ValueError, match="finish_reason='length'"):
        review.parse(_choice('{"status"', 'length'))
    with pytest.raises(ValueError, match='not JSON'):
        review.parse(_choice('```json\n{}\n```'))


def test_empty_output_is_retried_once_then_fails(monkeypatch):
    import io
    import json

    valid = {'status': 'aligned', 'summary': 'Local refactor.', 'findings': []}
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'k')
    for replies, expected in (([_choice(''), _choice(json.dumps(valid))], valid), ([_choice(''), _choice('')], None)):
        calls = iter(replies)

        def fake_urlopen(_req, timeout):
            return io.BytesIO(json.dumps({'choices': [next(calls)]}).encode())

        monkeypatch.setattr(review, 'urlopen', fake_urlopen)
        if expected is None:
            with pytest.raises(review.EmptyOutput):
                review.ask('policy', 'content')
        else:
            assert review.ask('policy', 'content') == expected


def test_request_leaves_room_for_reasoning_within_the_job_timeout(monkeypatch):
    import io
    import json
    import re
    from pathlib import Path

    sent = {}
    valid = {'status': 'aligned', 'summary': 'Local refactor.', 'findings': []}
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'k')

    def fake_urlopen(req, timeout):
        sent['payload'] = json.loads(req.data)
        sent['timeout'] = timeout
        return io.BytesIO(json.dumps({'choices': [_choice(json.dumps(valid))]}).encode())

    monkeypatch.setattr(review, 'urlopen', fake_urlopen)
    review.ask('policy', 'content')
    payload = sent['payload']
    assert payload['thinking'] == {'type': 'enabled'}
    assert payload['max_tokens'] >= 64_000
    workflow = Path(__file__).resolve().parents[4] / '.github/workflows/architecture-review.yml'
    minutes = int(re.search(r'timeout-minutes:\s*(\d+)', workflow.read_text()).group(1))
    assert sent['timeout'] * review.ATTEMPTS < minutes * 60 - 60

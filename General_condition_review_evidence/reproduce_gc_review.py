# Reproduction harness for General_condition 0.3.0 Stage A (3e2db1d).
# Usage: python reproduce_gc_review.py PATH_TO_EXTRACTED_V030
# Creates only temporary local Git repositories. No GitHub access or real customer data.
# The race uses a deterministic barrier before write_plan, with real Git operations.
# Adapted from the harness used in the review, not a patch to the upstream repository.
# Tested original harness on Linux, Python 3.13.5, Git 2.47.3.
import sys, os, tempfile, importlib.util, pathlib, subprocess, json, concurrent.futures, time
ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
spec = importlib.util.spec_from_file_location('t', str(ROOT / 'tests' / 'test_protocol.py'))
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
P = pathlib.Path
with tempfile.TemporaryDirectory(prefix='gc_extra_') as tmp:

    def run(args, cwd):
        rc, out = t.run(args, str(cwd))
        assert rc == 0, (args, rc, out)
        return out.strip()

    def test(label, f):
        try:
            result = f()
            print(label, json.dumps(result, ensure_ascii=False), flush=True)
        except Exception as e:
            print(label, 'ERROR', repr(e), flush=True)

    def fixture(n):
        team = t.make_team(tmp, n)
        a = team['anna']
        b = team['boris']
        c = P(t.ctx(a))
        d = P(t.ctx(b))
        run(['git', 'switch', 'master'], c)
        run(['git', 'switch', 'master'], d)
        return (a, b, c, d)

    def commit(c):
        run(['git', 'commit', '-am', 'fixture'], c)
        run(['git', 'push'], c)

    def staged():
        a, b, c, d = fixture('staged')
        (c / 'private.csv').write_text('SYNTHETIC-NOT-REAL', encoding='utf-8')
        run(['git', 'add', 'private.csv'], c)
        rc, out = t.plan(a, 'claim', '1.1')
        return {'rc': rc, 'remote_files': t.last_context_commit(a)[0], 'staged_after': run(['git', 'diff', '--cached', '--name-only'], c), 'warning': 'private.csv' in out}

    def memory():
        a, b, c, d = fixture('memory')
        f = c / 'MEMORY.md'
        original = f.read_text(encoding='utf-8')
        f.write_text(original + '\nSANITIZED\n', encoding='utf-8')
        run(['git', 'add', 'MEMORY.md'], c)
        f.write_text(original + '\nSYNTHETIC_UNSTAGED_SECRET\n', encoding='utf-8')
        rc, out = t.plan(a, 'claim', '1.1')
        text = run(['git', 'show', 'origin/master:MEMORY.md'], c)
        return {'rc': rc, 'unstaged_sent': 'SYNTHETIC_UNSTAGED_SECRET' in text, 'staged_sent': 'SANITIZED' in text}

    def done():
        a, b, c, d = fixture('done')
        codes = [t.plan(a, x, '1.1')[0] for x in ('claim', 'review', 'done')]
        rc, out = t.plan(b, 'claim', '1.2')
        return {'codes': codes, 'dependent_claim': rc, 'remote': t.remote_line(b, '1.2'), 'project_branches': run(['git', 'branch', '-r'], a)}

    def stale():
        a, b, c, d = fixture('stale')
        t.plan(a, 'claim', '2.1')
        t.plan(a, 'review', '2.1')
        f = c / 'CHECK_LIST.md'
        import re
        f.write_text(re.sub('(2\\.1 .* - anna, )\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}( UTC)', '\\g<1>2020-01-01 00:00\\g<2>', f.read_text(encoding='utf-8')), encoding='utf-8')
        commit(c)
        rc, out = t.plan(b, 'release', '2.1', '--stale')
        return {'rc': rc, 'output': out, 'remote': t.remote_line(b, '2.1')}

    def commitfail():
        a, b, c, d = fixture('commitfail')
        hook = P(run(['git', 'rev-parse', '--path-format=absolute', '--git-path', 'hooks'], c)) / 'pre-commit'
        hook.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
        hook.chmod(493)
        rc, out = t.plan(a, 'claim', '1.1')
        hook.unlink()
        rc2, out2 = t.plan(a, 'claim', '1.1')
        return {'rc': rc, 'remote': t.remote_line(a, '1.1'), 'local_status': run(['git', 'status', '--porcelain'], c), 'retry_rc': rc2, 'retry_output': out2}

    def invalid():
        a, b, c, d = fixture('invalid')
        f = c / 'CHECK_LIST.md'
        f.write_text('- [~] 1.1 X (проверка: x) - anna, 2026-99-99 25:99 UTC\n- [v] 1.2 Y (после 1.1) (проверка: x) - boris, 2026-01-01 00:00 UTC\n- [~] 2.1 Z (проверка: x) - anna, 2026-01-01 00:00 UTC\n', encoding='utf-8')
        commit(c)
        rc, o = t.plan(a, 'check')
        rc2, o2 = t.plan(a, 'status')
        return {'check_rc': rc, 'status_rc': rc2, 'status_tail': o2[-550:]}

    def missing():
        path = P(tmp) / 'missing'
        path.mkdir()
        (path / 'plan.py').write_bytes((ROOT / 'template_team' / 'plan.py').read_bytes())
        (path / 'CHECK_LIST.md').write_text('# empty\n', encoding='utf-8')
        rc, out = t.run([sys.executable, str(path / 'plan.py'), 'check'], str(path))
        return {'rc': rc, 'output': out}

    def wrongupstream():
        a, b, c, d = fixture('upstream')
        run(['git', 'push', 'origin', 'HEAD:refs/heads/other'], c)
        run(['git', 'branch', '--set-upstream-to=origin/other'], c)
        run(['git', 'config', 'push.default', 'upstream'], c)
        rc, out = t.plan(a, 'claim', '1.1')
        return {'rc': rc, 'master': t.remote_line(a, '1.1'), 'other': [x for x in run(['git', 'show', 'origin/other:CHECK_LIST.md'], c).splitlines() if '1.1 ' in x], 'output': out}

    def sameclone():
        a, b, c, d = fixture('sameclone')
        marker = P(tmp) / 'paused'
        resume = P(tmp) / 'resume'
        runner = P(tmp) / 'pause.py'
        runner.write_text("import importlib.util, sys, pathlib, time\np=pathlib.Path(sys.argv[1]); marker=pathlib.Path(sys.argv[2]); resume=pathlib.Path(sys.argv[3]); spec=importlib.util.spec_from_file_location('plan',p); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); original=m.write_plan\ndef wait(path,lines):\n marker.touch()\n while not resume.exists(): time.sleep(.02)\n original(path,lines)\nm.write_plan=wait\nm.change_mark('claim','2.1',False)\n", encoding='utf-8')
        proc = subprocess.Popen([sys.executable, str(runner), str(c / 'plan.py'), str(marker), str(resume)], cwd=a, env=t.ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        try:
            until = time.monotonic() + 30
            while not marker.exists() and time.monotonic() < until:
                if proc.poll() is not None:
                    raise RuntimeError(proc.communicate())
                time.sleep(0.03)
            assert marker.exists(), 'barrier timeout'
            rc, out = t.plan(a, 'claim', '1.1')
            resume.touch()
            out2, _ = proc.communicate(timeout=30)
            return {'first_rc': rc, 'second_rc': proc.returncode, 'first_line': t.remote_line(a, '1.1'), 'second_line': t.remote_line(a, '2.1'), 'first_output': out, 'second_output': out2}
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    tasks = [('staged_allowlist', staged), ('unstaged_memory', memory), ('premature_done', done), ('stale_branch', stale), ('failed_commit', commitfail), ('invalid_date', invalid), ('missing_setup', missing), ('wrong_upstream', wrongupstream), ('same_clone_race', sameclone)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as e:
        list(e.map(lambda x: test(*x), tasks))

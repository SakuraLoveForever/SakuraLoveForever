"""Real Windows PowerShell 5.1 + Git publication against a temporary local remote."""
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from contextlib import contextmanager
from pathlib import Path


@unittest.skipUnless(os.name == "nt", "Windows scheduled publisher")
class PublishTests(unittest.TestCase):
    def test_midnight_publishes_each_successful_collector_and_retries_failures(self):
        for failed in ('activity', 'plans', 'both'):
            with self.subTest(failed=failed), tempfile.TemporaryDirectory(prefix='sakura-midnight-test-') as temporary:
                root = Path(temporary)
                repo, remote = root / 'checkout', root / 'remote.git'
                scripts = repo / 'scripts'
                scripts.mkdir(parents=True)
                source = Path(__file__).resolve().parents[1]
                shutil.copyfile(source / 'scripts/sync-profile.ps1', scripts / 'sync-profile.ps1')
                (repo / '.gitignore').write_text('__pycache__/\n*.tmp\n')
                assets = repo / 'assets'
                assets.mkdir()
                names = ['codex-activity-daily.svg', 'codex-activity-weekly.svg',
                         'codex-activity-cumulative.svg', 'codex-plan-timeline.svg']
                for name in names:
                    (assets / name).write_text('old')
                for kind, outputs in [('activity', names[:3]), ('plans', names[3:])]:
                    (scripts / f'codex_{kind}.py').write_text(textwrap.dedent(f'''\
                        import os
                        from pathlib import Path
                        root = Path(__file__).resolve().parents[1]
                        if os.environ['FAILED_COLLECTOR'] in ('{kind}', 'both'):
                            raise SystemExit(1)
                        for name in {outputs!r}:
                            (root / 'assets' / name).write_text('new')
                        '''))

                def git(*args, cwd=repo):
                    return subprocess.run(['git', *args], cwd=cwd, check=True,
                                          capture_output=True, text=True).stdout

                git('init', '--initial-branch=main')
                git('config', 'user.name', 'Local test')
                git('config', 'user.email', 'test@example.invalid')
                git('add', '.')
                git('commit', '-m', 'seed')
                git('init', '--bare', '--initial-branch=main', str(remote))
                git('remote', 'add', 'origin', str(remote))
                git('push', '-u', 'origin', 'main')
                environment = dict(os.environ, LOCALAPPDATA=str(root / 'appdata'), FAILED_COLLECTOR=failed)
                result = subprocess.run(
                    ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                     str(scripts / 'sync-profile.ps1'), '-Publish', '-CodexActivity'],
                    env=environment, capture_output=True, timeout=60)
                self.assertNotEqual(result.returncode, 0)
                for index, name in enumerate(names):
                    kind = 'activity' if index < 3 else 'plans'
                    expected = 'old' if failed in (kind, 'both') else 'new'
                    self.assertEqual(git('show', f'main:assets/{name}', cwd=remote), expected)
                self.assertEqual(git('status', '--porcelain').strip(), '')
                for path in root.rglob('*'):
                    if path.is_file():
                        path.chmod(0o666)

    def test_native_stderr_progress_does_not_interrupt_a_successful_git_push(self):
        with tempfile.TemporaryDirectory(prefix="sakura-publish-test-") as temporary:
            root = Path(temporary)
            repo, remote = root / "checkout", root / "remote.git"
            repo.mkdir()
            scripts = repo / "scripts"
            scripts.mkdir()
            source = Path(__file__).resolve().parents[1]
            shutil.copyfile(source / "scripts/sync-profile.ps1", scripts / "sync-profile.ps1")
            (scripts / "profile_stats.py").write_text(textwrap.dedent("""\
                import json
                import sys
                from pathlib import Path

                assert sys.argv[1:] == ["collect", "--codex-only", "--retain-codex-history"], sys.argv
                root = Path(__file__).resolve().parents[1]
                badges = root / "data/badges"
                badges.mkdir(parents=True)
                snapshot = {"tools": {"codex": {"active_ms": 120000}}}
                (root / "data/ai-usage.json").write_text(json.dumps(snapshot))
                for name in ("codex-tokens", "codex-time", "updated"):
                    (badges / (name + ".json")).write_text("{}\\n")
                (root / "assets").mkdir()
                (root / "assets/ai-usage.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\n")
                (root / "assets/codex-overview.svg").write_text("<svg>local Codex overview</svg>")
                print("Collector progress", file=sys.stderr)
                """))
            (scripts / "codex_activity.py").write_text(textwrap.dedent("""\
                from pathlib import Path
                root = Path(__file__).resolve().parents[1]
                for name in ('daily', 'weekly', 'cumulative'):
                    (root / 'assets' / ('codex-activity-' + name + '.svg')).write_text('account activity')
                """))
            (repo / ".gitignore").write_text("__pycache__/\n*.tmp\n")

            def git(*args, cwd=repo):
                return subprocess.run(["git", *args], cwd=cwd, check=True,
                                      capture_output=True, text=True)

            git("init", "--initial-branch=main")
            git("config", "user.name", "Local test")
            git("config", "user.email", "test@example.invalid")
            git("add", ".")
            git("commit", "-m", "seed")
            git("init", "--bare", "--initial-branch=main", str(remote))
            git("remote", "add", "origin", str(remote))
            git("push", "-u", "origin", "main")
            environment = dict(os.environ, LOCALAPPDATA=str(root / "appdata"))
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(scripts / "sync-profile.ps1"), "-Publish"],
                env=environment, capture_output=True, text=True, errors='replace', timeout=180,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(git("status", "--porcelain").stdout.strip(), "")
            self.assertEqual(git("rev-parse", "HEAD").stdout,
                             git("rev-parse", "main", cwd=remote).stdout)
            data = json.loads(git("show", "main:data/ai-usage.json", cwd=remote).stdout)
            self.assertEqual(set(data["tools"]), {"codex"})
            self.assertTrue((repo / "assets/ai-usage.png").exists())
            self.assertEqual(git("show", "main:assets/codex-overview.svg", cwd=remote).stdout.strip(),
                             "<svg>local Codex overview</svg>")
            for name in ('daily', 'weekly', 'cumulative'):
                self.assertEqual(git('show', f'main:assets/codex-activity-{name}.svg', cwd=remote).stdout,
                                 'account activity')
            # Windows Git sets read-only object bits; clear them for TemporaryDirectory cleanup.
            for path in root.rglob("*"):
                if path.is_file():
                    path.chmod(0o666)

    @contextmanager
    def hourly_repository(self):
        with tempfile.TemporaryDirectory(prefix='sakura-hourly-test-') as temporary:
            root = Path(temporary)
            repo, remote = root / 'checkout', root / 'remote.git'
            scripts = repo / 'scripts'
            scripts.mkdir(parents=True)
            source = Path(__file__).resolve().parents[1]
            shutil.copyfile(source / 'scripts/sync-profile.ps1', scripts / 'sync-profile.ps1')
            (repo / '.gitignore').write_text('__pycache__/\n*.tmp\ncollector-calls.txt\n')
            (repo / 'README.md').write_text('local publisher fixture')
            outputs = {
                'profile': ['data/ai-usage.json', 'data/badges/codex-tokens.json',
                            'data/badges/codex-time.json', 'data/badges/updated.json',
                            'assets/ai-usage.png', 'assets/codex-overview.svg'],
                'activity': ['assets/codex-activity-daily.svg', 'assets/codex-activity-weekly.svg',
                             'assets/codex-activity-cumulative.svg'],
            }
            untouched = ['data/badges/dsh-tokens.json', 'data/badges/aliyun-tokens.json',
                         'assets/codex-plan-timeline.svg']
            for name in sum(outputs.values(), []) + untouched:
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('old')
            for kind, filename in [('profile', 'profile_stats.py'), ('activity', 'codex_activity.py')]:
                arguments = ['collect', '--codex-only', '--retain-codex-history'] if kind == 'profile' else []
                (scripts / filename).write_text(textwrap.dedent(f'''\
                    import os
                    import subprocess
                    import sys
                    from pathlib import Path
                    VERSION = 'local'
                    assert sys.argv[1:] == {arguments!r}, sys.argv
                    root = Path(__file__).resolve().parents[1]
                    with (root / 'collector-calls.txt').open('a') as log:
                        log.write('{kind}:' + VERSION + '\\n')
                    if '{kind}' == 'profile' and os.environ.get('CONCURRENT_WRITER'):
                        subprocess.run(['git', '-C', os.environ['CONCURRENT_WRITER'],
                                        'push', 'origin', 'main'], check=True, capture_output=True)
                    failed = os.environ.get('FAIL_SOURCE') in ('{kind}', 'both')
                    if failed and os.environ.get('PARTIAL_WRITE'):
                        (root / {outputs[kind][0]!r}).write_text('partial')
                        (root / {outputs[kind][-1]!r}).write_text('partial')
                    if failed:
                        raise SystemExit(1)
                    for name in {outputs[kind]!r}:
                        path = root / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text('new:' + VERSION)
                    '''))

            def git(*args, cwd=repo):
                return subprocess.run(['git', *args], cwd=cwd, check=True,
                                      capture_output=True, text=True).stdout

            git('init', '--initial-branch=main')
            git('config', 'user.name', 'Local test')
            git('config', 'user.email', 'test@example.invalid')
            git('config', 'core.autocrlf', 'false')
            git('add', '.')
            git('commit', '-m', 'seed')
            git('init', '--bare', '--initial-branch=main', str(remote))
            git('remote', 'add', 'origin', str(remote))
            git('push', '-u', 'origin', 'main')
            try:
                yield root, repo, remote, git, outputs, untouched
            finally:
                for path in root.rglob('*'):
                    if path.is_file():
                        path.chmod(0o666)

    def run_hourly(self, root, repo, *, publish=True, **extra):
        environment = dict(os.environ, LOCALAPPDATA=str(root / 'appdata'))
        environment.update(extra)
        arguments = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                     '-File', str(repo / 'scripts/sync-profile.ps1')]
        if publish:
            arguments.append('-Publish')
        return subprocess.run(arguments, cwd=repo, env=environment, capture_output=True,
                              text=True, errors='replace', timeout=120)

    def clone_writer(self, root, remote, git):
        peer = root / 'writer'
        git('clone', str(remote), str(peer), cwd=root)
        git('config', 'user.name', 'Concurrent test', cwd=peer)
        git('config', 'user.email', 'concurrent@example.invalid', cwd=peer)
        git('config', 'core.autocrlf', 'false', cwd=peer)
        return peer

    def test_hourly_sources_publish_independently_and_restore_partial_failures(self):
        for failed in ('none', 'profile', 'activity', 'both'):
            with self.subTest(failed=failed), self.hourly_repository() as fixture:
                root, repo, remote, git, outputs, untouched = fixture
                result = self.run_hourly(root, repo, FAIL_SOURCE=failed, PARTIAL_WRITE='1')
                self.assertEqual(result.returncode == 0, failed == 'none', result.stdout + result.stderr)
                for kind, names in outputs.items():
                    expected = 'old' if failed in (kind, 'both') else 'new:local'
                    for name in names:
                        self.assertEqual(git('show', f'main:{name}', cwd=remote), expected)
                        self.assertEqual((repo / name).read_text(), expected)
                for name in untouched:
                    self.assertEqual(git('show', f'main:{name}', cwd=remote), 'old')
                self.assertEqual((repo / 'collector-calls.txt').read_text().splitlines(),
                                 ['profile:local', 'activity:local'])
                self.assertEqual(git('status', '--porcelain').strip(), '')

    def test_pull_updates_collectors_and_reloads_changed_publisher_once_before_collecting(self):
        with self.hourly_repository() as fixture:
            root, repo, remote, git, outputs, _ = fixture
            peer = self.clone_writer(root, remote, git)
            publisher = peer / 'scripts/sync-profile.ps1'
            publisher.write_text(publisher.read_text() + "\nWrite-Output 'PUBLISHER_RELOADED_FROM_REMOTE'\n")
            for filename in ('profile_stats.py', 'codex_activity.py'):
                path = peer / 'scripts' / filename
                path.write_text(path.read_text().replace("VERSION = 'local'", "VERSION = 'remote'"))
            git('add', 'scripts', cwd=peer)
            git('commit', '-m', 'update publisher and collectors', cwd=peer)
            git('push', 'origin', 'main', cwd=peer)
            result = self.run_hourly(root, repo)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count('PUBLISHER_RELOADED_FROM_REMOTE'), 1)
            self.assertEqual((repo / 'collector-calls.txt').read_text().splitlines(),
                             ['profile:remote', 'activity:remote'])
            for name in sum(outputs.values(), []):
                self.assertEqual(git('show', f'main:{name}', cwd=remote), 'new:remote')
            self.assertEqual(git('status', '--porcelain').strip(), '')

    def test_dirty_publisher_and_failed_initial_pull_do_not_start_collectors(self):
        for blocker in ('dirty', 'offline'):
            with self.subTest(blocker=blocker), self.hourly_repository() as fixture:
                root, repo, remote, git, _, _ = fixture
                if blocker == 'dirty':
                    (repo / 'README.md').write_text('user edit')
                else:
                    git('remote', 'set-url', 'origin', str(root / 'unavailable.git'))
                result = self.run_hourly(root, repo)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((repo / 'collector-calls.txt').exists())
                if blocker == 'dirty':
                    self.assertEqual((repo / 'README.md').read_text(), 'user edit')
                self.assertEqual(git('show', 'main:README.md', cwd=remote), 'local publisher fixture')

    def test_failed_collector_removes_only_its_new_files_and_restores_existing_edits(self):
        with self.hourly_repository() as fixture:
            root, repo, _, _, outputs, _ = fixture
            existing = repo / outputs['profile'][0]
            existing.write_text('unpublished local edit')
            absent = repo / outputs['profile'][-1]
            absent.unlink()
            result = self.run_hourly(root, repo, publish=False, FAIL_SOURCE='profile', PARTIAL_WRITE='1')
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(existing.read_text(), 'unpublished local edit')
            self.assertFalse(absent.exists())
            for name in outputs['activity']:
                self.assertEqual((repo / name).read_text(), 'new:local')

    def test_remote_update_during_collection_is_rebased_before_push(self):
        with self.hourly_repository() as fixture:
            root, repo, remote, git, outputs, _ = fixture
            peer = self.clone_writer(root, remote, git)
            (peer / 'concurrent.md').write_text('cloud metrics update')
            git('add', 'concurrent.md', cwd=peer)
            git('commit', '-m', 'concurrent cloud update', cwd=peer)
            result = self.run_hourly(root, repo, CONCURRENT_WRITER=str(peer))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(git('show', 'main:concurrent.md', cwd=remote), 'cloud metrics update')
            for name in sum(outputs.values(), []):
                self.assertEqual(git('show', f'main:{name}', cwd=remote), 'new:local')
            self.assertEqual(git('rev-parse', 'HEAD'), git('rev-parse', 'main', cwd=remote))
            self.assertEqual(git('status', '--porcelain').strip(), '')

    def test_rejected_push_keeps_local_commit_for_next_run(self):
        with self.hourly_repository() as fixture:
            root, repo, remote, git, _, _ = fixture
            hook = remote / 'hooks/pre-receive'
            hook.write_text('#!/bin/sh\nexit 1\n', newline='\n')
            hook.chmod(0o755)
            rejected = self.run_hourly(root, repo)
            self.assertNotEqual(rejected.returncode, 0)
            retained = git('rev-parse', 'HEAD')
            self.assertNotEqual(retained, git('rev-parse', 'main', cwd=remote))
            self.assertEqual(git('status', '--porcelain').strip(), '')
            hook.unlink()
            retried = self.run_hourly(root, repo)
            self.assertEqual(retried.returncode, 0, retried.stdout + retried.stderr)
            self.assertEqual(retained, git('rev-parse', 'HEAD'))
            self.assertEqual(retained, git('rev-parse', 'main', cwd=remote))

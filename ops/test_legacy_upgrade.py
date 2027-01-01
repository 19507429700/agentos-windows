"""Run the documented member commands against actual old Git history in a disposable home."""
import os
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WIN = (ROOT / 'Team-Update.cmd').exists()
SYSTEM = 'windows' if WIN else 'mac'
SUFFIX = '.cmd' if WIN else '.command'
URL = 'https://github.com/19507429700/agentos-' + SYSTEM + '.git'
FIRST = '78bbe66500c3c8b65091adacdefcc28226bfbaa1' if WIN else '5aaf197ce99899003204e5e447b9ef01d7184a58'
BEFORE = '88bba0e67dd077045fe8701be6d48a4cbd360521' if WIN else '73017b798971a98e532c213d27fcb2ebcb87e62f'
BOOT = r'''& {
  $ErrorActionPreference='Stop'
  $PSNativeCommandUseErrorActionPreference=$false
  $rc=$null
  $tmp=[IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetTempPath()) ("AgentOS-"+[guid]::NewGuid())))
  $dir=New-Item -ItemType Directory -Path $tmp -ErrorAction Stop
  try {
    foreach($n in 1..3) {
      git -c http.version=HTTP/1.1 -c http.lowSpeedLimit=100 -c http.lowSpeedTime=20 clone -q --single-branch -b main https://github.com/19507429700/agentos-windows.git "$tmp\$n"
      if ($LASTEXITCODE -eq 0) { & "$tmp\$n\Team-Update.cmd" bootstrap; $rc=$LASTEXITCODE; break }
      if ($n -lt 3) { Start-Sleep -Seconds $n }
    }
    if ($null -eq $rc) { throw 'GitHub 连接失败，未更新。请使用管理员核验的离线备用方式。' }
  } finally {
    $dir.Refresh()
    if ($dir.Exists -and $dir.FullName -eq $tmp -and !($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Remove-Item -LiteralPath $tmp -Recurse -Force }
  }
  $global:LASTEXITCODE=$rc
  if ($rc -ne 0) {
    $argvPS=[Environment]::GetCommandLineArgs()
    if ($argvPS -match '^-(c|command|e|enc|encodedcommand|f|file|noninteractive)$' -and !($argvPS -match '^-noexit$')) { exit $rc }
    throw "更新尚未完成，退出码 $rc，请看上方提示。"
  }
}'''
OFFLINE = r'''& {
  $ErrorActionPreference='Stop'
  $PSNativeCommandUseErrorActionPreference=$false
  $rc=$null
  $tmp=[IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetTempPath()) ("AgentOS-"+[guid]::NewGuid())))
  $dir=New-Item -ItemType Directory -Path $tmp -ErrorAction Stop
  try {
    $file=Get-Item -LiteralPath $env:AGENTOS_UPDATE_BUNDLE -ErrorAction Stop
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint -or $env:AGENTOS_UPDATE_COMMIT -cnotmatch '^[0-9a-f]{40}$' -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne $env:AGENTOS_UPDATE_SHA256) { throw '离线文件核验失败' }
    git clone -q --no-checkout --single-branch -b main "$($file.FullName)" "$tmp\repo"
    if ($LASTEXITCODE -ne 0) { throw '无法读取离线文件' }
    $hash=git -C "$tmp\repo" rev-parse HEAD
    if ($LASTEXITCODE -or $hash -cne $env:AGENTOS_UPDATE_COMMIT) { throw '离线提交与正式版本不符' }
    git -C "$tmp\repo" checkout -q --detach $hash
    if ($LASTEXITCODE -ne 0) { throw '离线解包失败' }
    & "$tmp\repo\Team-Update.cmd" bootstrap
    $rc=$LASTEXITCODE
  } finally {
    $dir.Refresh()
    if ($dir.Exists -and $dir.FullName -eq $tmp -and !($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Remove-Item -LiteralPath $tmp -Recurse -Force }
  }
  $global:LASTEXITCODE=$rc
  if ($rc -ne 0) {
    $argvPS=[Environment]::GetCommandLineArgs()
    if ($argvPS -match '^-(c|command|e|enc|encodedcommand|f|file|noninteractive)$' -and !($argvPS -match '^-noexit$')) { exit $rc }
    throw "更新尚未完成，退出码 $rc，请看上方提示。"
  }
}'''
UPDATE = r'''& "$env:USERPROFILE\AgentOS\Team-Update.cmd"'''
CLOUD = r'''& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd"'''
BASH = '/bin/bash' if os.name != 'nt' else str(Path(shutil.which('git')).parent.parent / 'bin/bash.exe')
LEGACY = ('Team-Cloud' + SUFFIX, 'Team-Update' + SUFFIX)
NATIVE = (WIN and sys.platform == 'win32') or (not WIN and sys.platform == 'darwin')


@unittest.skipUnless(NATIVE, 'requires the client OS')
class LegacyCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='legacy-')
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.home = self.work / 'member files'
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if k.upper() in ('SYSTEMROOT', 'WINDIR', 'PATH', 'PATHEXT', 'COMSPEC', 'PROGRAMFILES', 'PROGRAMFILES(X86)')}
        for k in ('HOME','USERPROFILE','TMP','TEMP','TMPDIR','LOCALAPPDATA','APPDATA','XDG_CONFIG_HOME'):
            self.env[k] = self.home.as_posix()
        self.env.update(GIT_CONFIG_GLOBAL=str(self.work / 'test.gitconfig'), GIT_CONFIG_NOSYSTEM='1',
                        GIT_ALLOW_PROTOCOL='file', GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never',
                        PSModuleAnalysisCachePath=str(self.work / 'powershell-cache'),
                        GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@localhost',
                        GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@localhost',
                        PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        self.team, self.local = self.work / 'team', self.home / 'AgentOS'
        self.git(self.work, 'config', '--global', 'core.autocrlf', 'true' if WIN else 'false')
        self.git(self.work, 'clone', '-q', '--no-tags', '--no-hardlinks', str(ROOT), str(self.team))
        self.git(self.team, 'checkout', '-q', '-B', 'main')
        self.target = self.git(self.team, 'rev-parse', 'HEAD')
        self.git(self.work, 'config', '--global', 'url.' + self.team.as_uri() + '.insteadOf', URL)
        self.files = {}

    def git(self, cwd, *args):
        p = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, env=self.env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-550:])
        return p.stdout.decode('utf8').strip()

    def prepare(self, start=FIRST, committed=False):
        self.git(self.work, 'clone', '-q', '--no-tags', '--no-hardlinks', str(self.team), str(self.local))
        self.git(self.local, 'checkout', '-q', '-B', 'my-notes', start)
        self.git(self.local, 'remote', 'set-url', 'origin', 'https://example.invalid/personal.git')
        self.git(self.local, 'remote', 'add', 'upstream', URL)
        self.remotes = self.git(self.local, 'remote', '-v')
        if start == FIRST:
            for name in LEGACY:
                self.assertFalse((self.local / name).exists())
        for name in ('kb/profile.md', 'kb/people/示例.md', 'kb/daily/2026-12-01.md',
                     'kb/projects/demo.md', 'raw/ai/session.md', 'raw/feishu/fixture.md', 'raw/wechat/fixture.md'):
            f = self.local / 'spaces/me' / name
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_bytes(('personal fixture ' + name + '\n').encode('utf8'))
            self.files[f] = f.read_bytes()
        if committed:
            self.git(self.local, 'add', '--', 'spaces/me/kb/profile.md')
            self.git(self.local, 'commit', '-q', '-m', 'personal note')
        self.start = self.git(self.local, 'rev-parse', 'HEAD')

    def launch(self, command):
        # Exercise both published blocks verbatim. A trailer can mask a lost exit code.
        script = command if command in (BOOT, OFFLINE) else command + '; exit $LASTEXITCODE'
        args = (['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script]
                if WIN else [BASH, '-c', command])
        return subprocess.run(args, cwd=self.work, env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=100)

    def intact(self):
        for path, original in self.files.items():
            self.assertEqual(original, path.read_bytes())
        self.assertEqual(self.git(self.local, 'remote', '-v'), self.remotes)
        self.assertEqual(self.git(self.local, 'branch', '--show-current'), 'my-notes')
        self.assertFalse((self.home / 'AgentOS-TeamSync/binding.dat').exists())
        self.assertFalse((self.home / '.agentos/team-cloud/device.json').exists())

    def success(self, command):
        run = self.launch(command)
        self.assertEqual(run.returncode, 4, run.stdout[-1200:])
        self.assertEqual(run.stdout.count(b'UPDATE PARTIAL'), 1, run.stdout[-1200:])
        self.assertIn(self.target.encode(), run.stdout)
        self.assertNotIn(b'SETUP CONFIGURED', run.stdout)
        self.git(self.local, 'merge-base', '--is-ancestor', self.target, 'HEAD')
        self.git(self.local, 'merge-base', '--is-ancestor', self.start, 'HEAD')
        self.assertEqual(self.git(self.local, 'diff', '--name-only', self.target, '--', 'ops', *LEGACY), '')
        for name in LEGACY:
            self.assertTrue((self.local/name).is_file())
        self.intact()

    def test_manual_and_ai_guides_use_the_exercised_commands(self):
        for filename in ('member-setup.md', 'member-ai.md'):
            doc = (ROOT / 'docs' / filename).read_text('utf8')
            commands = ["\n".join(part.splitlines()[1:]).strip() for part in doc.split('~~~')[1::2]
                        if part.startswith('powershell' if WIN else 'bash')]
            self.assertEqual(commands, [BOOT, UPDATE, CLOUD, CLOUD + ' check'])
            self.assertNotIn('--depth 1', doc)
        fallback=(ROOT/'docs/member-offline.md').read_text('utf8')
        self.assertIn('~~~'+('powershell' if WIN else 'bash')+'\n'+OFFLINE+'\n~~~',fallback)

    def test_documented_blocks_clean_temp_and_return_exact_child_exit(self):
        # A local synthetic remote makes success, failure and partial deterministic.
        entry = self.team/'Team-Update.cmd'
        entry.write_bytes(b'@echo off\r\nif not "%~1"=="bootstrap" exit /b 99\r\nexit /b %FIXTURE_RC%\r\n')
        self.git(self.team, 'add', '--', entry.name)
        self.git(self.team, 'commit', '-qm', 'exit code fixture')
        data = self.home/'fixture offline.bundle'
        self.git(self.team, 'bundle', 'create', str(data), 'refs/heads/main')
        self.env.update(AGENTOS_UPDATE_BUNDLE=str(data),
                        AGENTOS_UPDATE_COMMIT=self.git(self.team, 'rev-parse', 'HEAD'),
                        AGENTOS_UPDATE_SHA256=hashlib.sha256(data.read_bytes()).hexdigest())
        for name, block in [('online', BOOT), ('offline', OFFLINE)]:
            for code in (1, 4, 0):
                with self.subTest(source=name, code=code):
                    self.env['FIXTURE_RC'] = str(code)
                    run = self.launch(block)
                    self.assertEqual(run.returncode, code, run.stdout[-600:])
                    self.assertFalse(any(self.home.glob('AgentOS-*')))

    def test_no_runtime_is_not_a_complete_install(self):
        self.prepare()
        run = self.launch(BOOT)
        self.assertNotEqual(run.returncode,0,run.stdout[-450:])
        self.assertIn(b'UPDATE PARTIAL',run.stdout)
        self.assertNotIn(b'UPDATE OK',run.stdout)
        self.assertTrue((self.local / LEGACY[0]).is_file())
        self.intact()

    def test_bootstrap_custom_install_and_no_temp_checkout(self):
        self.local=self.home/'other directory'/'自定义 AgentOS'
        self.local.parent.mkdir()
        self.prepare('502cfe6cd0c590232c8f84e7304f9f450c2a8f52' if WIN else FIRST)
        self.env['AGENTOS_INSTALL_DIR']=str(self.local)
        self.success(BOOT)
        self.assertFalse(any(self.home.glob('AgentOS-*' if WIN else 'AgentOS.*')))

    def test_no_network_retry_without_merge_and_temp_cleanup(self):
        self.prepare()
        self.git(self.work,'config','--global','--unset-all','url.'+self.team.as_uri()+'.insteadOf')
        self.git(self.work,'config','--global','url.'+(self.work/'unreachable').as_uri()+'.insteadOf',URL)
        # The test transport changed. Git remote -v expands insteadOf.
        self.remotes=self.git(self.local,'remote','-v')
        trace=self.work/'trace.log'
        self.env['GIT_TRACE']=trace.as_posix()
        out=self.launch(BOOT)
        self.assertNotEqual(out.returncode,0,out.stdout[-420:])
        self.assertEqual(self.git(self.local,'rev-parse','HEAD'),self.start)
        self.assertEqual(trace.read_bytes().count(b'built-in: git clone '),3)
        self.assertFalse(any(self.home.glob('AgentOS-*' if WIN else 'AgentOS.*')))
        self.intact()

    def test_original_offline_bootstrap_rejects_bad_hash_and_commit(self):
        self.prepare()
        data=self.home/'official offline.bundle'
        self.git(self.team,'bundle','create',str(data),'refs/heads/main')
        self.env['AGENTOS_UPDATE_BUNDLE']=str(data)
        self.env['AGENTOS_UPDATE_COMMIT']=self.target
        self.env['AGENTOS_UPDATE_SHA256']='a'*64
        self.assertNotEqual(self.launch(OFFLINE).returncode,0)
        self.env['AGENTOS_UPDATE_SHA256']=hashlib.sha256(data.read_bytes()).hexdigest()
        self.env['AGENTOS_UPDATE_COMMIT']='e'*40
        self.assertNotEqual(self.launch(OFFLINE).returncode,0)
        self.assertEqual(self.git(self.local,'rev-parse','HEAD'),self.start)
        self.env['AGENTOS_UPDATE_COMMIT']=self.target
        self.success(OFFLINE)
        self.assertFalse(any(self.home.glob('AgentOS-*' if WIN else 'AgentOS.*')))

    def test_oldest_install_and_repeated_daily_update(self):
        self.prepare()
        self.success(BOOT)
        self.success(UPDATE)
        self.assertEqual(self.git(self.local, 'rev-parse', 'HEAD'), self.target)

    def test_oldest_with_committed_private_profile_repeats_bootstrap(self):
        self.prepare(committed=True)
        self.success(BOOT)
        head = self.git(self.local, 'rev-parse', 'HEAD')
        self.success(BOOT)
        self.assertEqual(self.git(self.local, 'rev-parse', 'HEAD'), head)
        self.assertEqual(self.git(self.local, 'diff', '--name-only', self.target, '--', 'spaces/me/kb/profile.md'), 'spaces/me/kb/profile.md')

    def test_cmd_returns_real_exit_status(self):
        folder=self.work/'rc probe'
        folder.mkdir()
        shutil.copy2(ROOT/'Team-Update.cmd',folder/'Team-Update.cmd')
        tool=folder/'ops/windows/team_update.ps1'
        tool.parent.mkdir(parents=True)
        for rc in (4,1,0):
            tool.write_text('param([switch]$Bootstrap)\nexit '+str(rc)+'\n','ascii')
            run=self.launch('& "'+str(folder/'Team-Update.cmd')+'" bootstrap')
            self.assertEqual(run.returncode,rc,run.stdout)

    def test_cmd_never_waits_for_key_on_open_pipe(self):
        self.prepare()
        for entry in LEGACY:
            (self.local/entry).write_bytes((ROOT/entry).read_bytes())
        for args in ([str(self.local/LEGACY[0]),"check"], [str(self.local/LEGACY[1])]):
            with subprocess.Popen(args, cwd=self.work, stdin=subprocess.PIPE, env=self.env,
                                  stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as child:
                try:
                    self.assertNotEqual(child.wait(timeout=15),0)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
    def test_upgrade_in_place_keeps_old_cmd_return_offset(self):
        previous = self.git(ROOT, 'show', BEFORE + ':Team-Update.cmd')
        for sep in ('\n', '\r\n'):
            offset = previous.replace('\n', sep).index('if errorlevel')
            current = (ROOT / 'Team-Update.cmd').read_text('ascii').replace('\n', sep)
            self.assertTrue(current[offset:].startswith('exit /b %errorlevel%'))

    def test_existing_326_runs_installed_command_and_keeps_binding(self):
        self.prepare(BEFORE)
        path = self.home / ('AgentOS-TeamSync/binding.dat' if WIN else '.agentos/team-cloud/device.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'fake binding')
        config = self.home / '.agentos' / 'bridge.env'
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_bytes(b'fixture only')
        run = self.launch(UPDATE)
        self.assertEqual(run.returncode, 0, run.stdout[-1200:])
        self.assertEqual(run.stdout.count(b'UPDATE OK'), 1, run.stdout[-1200:])
        self.assertEqual(self.git(self.local, 'rev-parse', 'HEAD'), self.target)
        self.assertEqual(path.read_bytes(), b'fake binding')
        self.assertEqual(config.read_bytes(), b'fixture only')
        self.assertEqual(self.git(self.local, 'remote', '-v'), self.remotes)
        for key, val in self.files.items():
            self.assertEqual(key.read_bytes(), val)

    def test_upgrade_325_with_blocked_old_updater(self):
        # Older update commands rejected edits to ordinary Markdown profiles.
        self.prepare('54a68eb2d628d5384b1b71d53021ea5790863af8' if WIN else '23aa7b6a52187f160f1fa4f8c2bbf5d3353ab988')
        self.assertTrue((self.local / LEGACY[1]).is_file())
        self.success(BOOT)

    def test_non_note_edits_block_before_merge(self):
        self.prepare()
        path = self.local / 'ops/collect_feishu.py'
        personal = path.read_bytes() + b'\n# local changes\n'
        path.write_bytes(personal)
        run = self.launch(BOOT)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(b'UPDATE OK', run.stdout)
        self.assertEqual(self.git(self.local, 'rev-parse', 'HEAD'), self.start)
        self.assertEqual(path.read_bytes(), personal)
        self.intact()

    def test_new_file_collision_stops_before_merge(self):
        self.prepare(committed=True)
        path = self.local / LEGACY[1]
        path.write_bytes(b'user file\n')
        with (self.local/'.git/info/exclude').open('a',encoding='utf8') as f:
            f.write('\n/' + LEGACY[1] + '\n')
        run = self.launch(BOOT)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(b'UPDATE OK', run.stdout)
        self.assertEqual(self.git(self.local, 'rev-parse', 'HEAD'), self.start)
        self.assertEqual(path.read_bytes(), b'user file\n')
        self.intact()

    def test_no_install_is_not_a_fresh_install(self):
        run = self.launch(BOOT)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(b'UPDATE OK', run.stdout)
        self.assertFalse(self.local.exists())

    def test_cloud_check_unbound_and_no_automatic_consent(self):
        self.prepare()
        self.success(BOOT)
        # No credentials or actual service calls. Use the installed runtime contract.
        if WIN:
            subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(self.home/'.agentos/venv')],
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        else:
            py = self.home/'.agentos/venv/bin/python'
            py.parent.mkdir(parents=True)
            py.symlink_to(sys.executable)
        status = self.launch(CLOUD+' check')
        self.assertIn(b'CHECK INCOMPLETE',status.stdout,status.stdout[-720:])
        self.assertNotEqual(status.returncode,0)
        setup = self.launch(CLOUD)
        self.assertNotEqual(setup.returncode,0)
        self.assertIn(b'Team-Cloud check',setup.stdout,setup.stdout[-720:])
        self.intact()

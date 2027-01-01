"""Exercise the shipped updater against a private, file-only Git fixture."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == "win32"
APP = "windows" if WIN else "mac"
ENTRY = "ops/windows/team_update.ps1" if WIN else "Team-Update.command"
PROFILE = "spaces/me/kb/profile.md"
RAW = "spaces/me/raw/ai/会话.md"


@unittest.skipUnless(sys.platform in ("win32", "darwin") and (ROOT / ENTRY).is_file(),
                     "Run on the matching client platform")
class TeamUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="team-update-")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.team, self.local = home / "team", home / "member folder"
        self.env = {k: v for k, v in os.environ.items()
                    if k.upper() in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC")}
        for key in ("HOME", "USERPROFILE", "USER_PROFILE", "APPDATA", "LOCALAPPDATA",
                    "XDG_CONFIG_HOME", "TMP", "TEMP", "TMPDIR"):
            self.env[key] = str(home)
        # Windows PowerShell can otherwise create its module cache relative to
        # the process working directory when running under a synthetic profile.
        self.env["PSModuleAnalysisCachePath"] = str(home / "ModuleAnalysisCache")
        self.env.update(GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
                        GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@localhost", GIT_COMMITTER_EMAIL="test@localhost")
        self.git(home, "init", "-b", "main", str(self.team))
        entry = self.team / ENTRY
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_bytes((ROOT / ENTRY).read_bytes().replace(b"\r\n", b"\n"))
        # This fixture only tests Git. Runtime provisioning has dedicated tests.
        if WIN:
            self.write(self.team, "ops/windows/team_runtime.ps1", "param([string]$Mode)\nWrite-Host 'checked runtime fixture'")
        else:
            self.write(self.team, "ops/mac_runtime.py", "print('checked runtime fixture')")
        for name in (PROFILE, RAW, "app.txt"):
            self.write(self.team, name, "base")
        self.commit(self.team)
        self.git(home, "clone", self.team.as_uri(), str(self.local))
        url = f"https://github.com/19507429700/agentos-{APP}.git"
        self.git(self.local, "config", "--local", f"url.{self.team.as_uri()}.insteadOf", url)

    def git(self, repo, *args):
        return subprocess.run(["git", *args], cwd=repo, env=self.env, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30).stdout

    @staticmethod
    def write(repo, name, text):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8") + b"\n")

    def commit(self, repo):
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-m", "fixture")
        return self.git(repo, "rev-parse", "HEAD").strip().decode("ascii")

    def advance(self, name="app.txt"):
        self.write(self.team, name, "team change")
        self.commit(self.team)

    def update(self, accept=True):
        def snapshot():
            return {p.relative_to(self.local): p.read_bytes() for p in self.local.rglob("*")
                    if ".git" not in p.relative_to(self.local).parts and p.is_file()
                    and (not accept or "spaces" in p.relative_to(self.local).parts)}

        before = snapshot()
        head = self.git(self.local, "rev-parse", "HEAD")
        state = self.git(self.local, "status", "--porcelain", "-uall")
        command = (["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "Bypass", "-File", str(self.local / ENTRY)] if WIN else ["bash", ENTRY])
        result = subprocess.run(command, cwd=self.local.parent if WIN else self.local, env=self.env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45)
        self.assertEqual(result.returncode == 0, accept, result.stdout)
        self.assertEqual(b"UPDATE OK" in result.stdout, accept, result.stdout)
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.git(self.local, "status", "--porcelain", "-uall"), state)
        if accept:
            target = self.git(self.team, "rev-parse", "HEAD").strip().decode("ascii")
            self.git(self.local, "merge-base", "--is-ancestor", target, "HEAD")
            self.assertEqual((self.local / "app.txt").read_bytes(), (self.team / "app.txt").read_bytes())
        else:
            self.assertEqual(self.git(self.local, "rev-parse", "HEAD"), head)

    def test_template_commits_and_deleted_notes_are_preserved(self):
        template = "spaces/me/kb/templates/合同 标准版.DOCX"
        self.write(self.local, template, "private template")
        self.write(self.local, "spaces/me/kb/templates/.gitkeep", "")
        self.commit(self.local)
        self.advance()
        (self.local / PROFILE).unlink()
        (self.local / "spaces/me/kb/templates/.gitkeep").unlink()
        self.update()
        self.assertFalse((self.local / PROFILE).exists())
        self.assertEqual((self.local / template).read_text().strip(), "private template")

    def test_renamed_old_note_keeps_both_paths_in_their_local_state(self):
        self.advance()
        moved=self.local / "spaces/me/kb/搬家.md"
        (self.local / PROFILE).rename(moved)
        self.update()
        self.assertTrue(moved.is_file())
        self.assertFalse((self.local / PROFILE).exists())

    def test_private_knowledge_base_formats_add_modify_delete(self):
        names = ['材料.文件.' + ext for ext in
                 'md txt csv json pdf doc docx xls xlsx ppt pptx png jpg jpeg gif webp svg'.split()]
        names.append('.gitkeep')
        for name in names:
            self.write(self.local, 'spaces/me/kb/nested/' + name, 'first')
            self.write(self.local, 'spaces/me/kb/remove/' + name, 'delete')
        self.commit(self.local)
        for name in names:
            self.write(self.local, 'spaces/me/kb/nested/' + name, 'modified')
            (self.local / 'spaces/me/kb/remove' / name).unlink()
            new_name = name if name == '.gitkeep' else name.upper()
            self.write(self.local, 'spaces/me/kb/' + new_name, 'untracked')
        self.advance()
        self.update()
        self.commit(self.local)
        self.advance('new-code.txt')
        self.update()

    def test_untracked_programs_unknown_and_double_extensions_block(self):
        self.advance()
        for suffix in ('exe', 'CMD', 'bat', 'Ps1', 'sh', 'py', 'vbs', 'zip', 'js'):
            with self.subTest(suffix=suffix):
                path = 'spaces/me/kb/nested/保留.pdf.' + suffix
                self.write(self.local, path, 'fixture')
                self.update(False)
                (self.local / path).unlink()
        self.update()

    def test_link_mode_in_private_commit_is_not_a_document(self):
        self.advance()
        # Use the Git index so the test does not need Windows symlink privileges.
        blob = self.git(self.local, 'rev-parse', 'HEAD:' + PROFILE).strip().decode('ascii')
        self.git(self.local, 'update-index', '--add', '--cacheinfo', '120000', blob,
                 'spaces/me/kb/link.pdf')
        self.git(self.local, 'commit', '-m', 'link fixture')
        self.update(False)

    def test_private_script_and_executable_bit_are_not_notes(self):
        self.advance()
        self.write(self.local,"spaces/me/kb/templates/bad.ps1","not a template")
        self.commit(self.local)
        self.update(False)

    def test_local_only_commit_not_in_the_team_must_not_replace_code(self):
        self.write(self.local,"app.txt","changed program")
        self.commit(self.local)
        self.update(False)

    def test_executable_note_is_rejected(self):
        self.advance()
        self.git(self.local,"update-index","--chmod=+x",PROFILE)
        self.git(self.local,"commit","-m","unsafe")
        self.update(False)

    def test_modified_profile_and_new_chinese_notes(self):
        self.advance()
        for name in ("profile.md", "people/测试 成员.md", "projects/更新计划.md", "daily/周一.md"):
            self.write(self.local, "spaces/me/kb/" + name, "个人笔记 " + name)
        self.update()

    def test_diverged_backup_remains_in_history(self):
        self.write(self.local, PROFILE, "个人备份")
        self.write(self.local, "spaces/me/kb/people/张 三.md", "成员")
        backup = self.commit(self.local)
        self.advance()
        self.write(self.local, PROFILE, "尚未备份")
        self.update()
        self.git(self.local, "merge-base", "--is-ancestor", backup, "HEAD")

    def test_team_changed_kb(self):
        self.advance(PROFILE)
        self.update(False)

    def test_team_changed_raw(self):
        self.advance(RAW)
        self.update(False)

    def test_staged_note(self):
        self.advance()
        self.write(self.local, PROFILE, "暂存")
        self.git(self.local, "add", PROFILE)
        self.update(False)

    def test_modified_program(self):
        self.advance("unrelated.txt")
        self.write(self.local, "app.txt", "local code")
        self.update(False)

    def test_diverged_non_note_commit(self):
        self.advance()
        self.write(self.local, "local.py", "# local")
        self.commit(self.local)
        self.update(False)

    def test_merge_in_progress_with_clean_index(self):
        self.advance()
        self.git(self.local, "fetch", "origin", "main")
        self.git(self.local, "merge", "--no-commit", "--no-ff", "-s", "ours", "FETCH_HEAD")
        marker = self.local / ".git/MERGE_HEAD"
        pending = marker.read_bytes()
        self.update(False)
        self.assertEqual(marker.read_bytes(), pending)

    def test_ignored_collision_with_diverged_notes(self):
        self.write(self.local, PROFILE, "个人备份")
        self.commit(self.local)
        name = "tools/本地 资料.txt"
        self.write(self.local, ".git/info/exclude", "/tools/")
        self.write(self.local, name, "private")
        self.advance(name)
        self.update(False)

    def test_untracked_file_collides_with_new_folder(self):
        self.write(self.local, "tools", "private")
        self.advance("tools/sample.txt")
        self.update(False)

    def test_verified_daily_bundle_refuses_mismatch(self):
        self.advance()
        data = self.team.parent / "team offline.bundle"
        self.git(self.team,"bundle","create",str(data),"refs/heads/main")
        self.env["AGENTOS_UPDATE_BUNDLE"]=str(data)
        self.env["AGENTOS_UPDATE_COMMIT"]="e"*40
        self.update(False)
        self.env["AGENTOS_UPDATE_COMMIT"]=self.git(self.team,"rev-parse","HEAD").strip().decode()
        self.update()

    def test_https_mirror_requires_exact_pin_after_main_outage(self):
        self.advance()
        source = "https://github.com/19507429700/agentos-" + APP + ".git"
        self.git(self.local,"config","--local","--unset-all","url."+self.team.as_uri()+".insteadOf")
        self.git(self.local,"config","--local","url."+(self.team.parent/"unreachable").as_uri()+".insteadOf",source)
        mirror="https://backup.invalid/office.git"
        self.git(self.local,"config","--local","url."+self.team.as_uri()+".insteadOf",mirror)
        self.git(self.local,"config","--local","agentos.mirrorUrl",mirror)
        self.git(self.local,"config","--local","agentos.mirrorCommit","0"*40)
        self.update(False)
        self.git(self.local,"config","--local","agentos.mirrorCommit",self.git(self.team,"rev-parse","HEAD").strip().decode())
        # Even a correctly pinned mirror is forbidden to unattended clients.
        self.env["AGENTOS_UPDATE_OFFICIAL_ONLY"] = "1"
        self.update(False)
        del self.env["AGENTOS_UPDATE_OFFICIAL_ONLY"]
        self.update()

    def test_up_to_date(self):
        head = self.git(self.local, "rev-parse", "HEAD")
        self.update()
        self.assertEqual(self.git(self.local, "rev-parse", "HEAD"), head)


if __name__ == "__main__":
    unittest.main()

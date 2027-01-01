"""Exercise PS 5.1 with an in-memory scheduler, never the host task library."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch
import venv

import member_env as envcheck

OPS=Path(__file__).resolve().parent


class Packages(unittest.TestCase):
    def probe(self,missing,mode='Update',fail=False):
        calls=[]
        def fake(args,**kw):
            if 'config' in args:
                return sp.CompletedProcess(args,1)
            if 'pip' in args:
                self.assertIn('--only-binary=:all:',args)
                self.assertNotIn('--upgrade',args)
                calls.append(args)
                if not fail:missing.clear()
                return sp.CompletedProcess(args,int(fail))
            return sp.CompletedProcess(args,int(args[-1] in ('import '+s for s in missing)))
        with patch.object(sys,'prefix','private-venv'):
            envcheck.check(mode,run=fake)
        return calls

    def test_old_venv_only_missing_modules_are_installed(self):
        calls=self.probe(set(('requests','bs4','zstandard','cryptography')))
        self.assertEqual(len(calls),1)
        self.assertEqual(set(calls[0][-4:]),{'cryptography','requests','beautifulsoup4','zstandard'})
        self.assertEqual(self.probe(set()),[])

    def test_source_priority_and_existing_config(self):
        def absent(*args,**kwargs):return sp.CompletedProcess([],1)
        def configured(*args,**kwargs):return sp.CompletedProcess([],0)
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(envcheck.pip_source([],configured,{}),[])
            self.assertTrue(envcheck.pip_source([],absent,{})[-1].startswith('https://pypi.tuna.'))
            os.environ['AGENTOS_PIP_INDEX']='http://unsafe.invalid'
            with self.assertRaises(RuntimeError):envcheck.pip_source([],absent,{})
            os.environ['AGENTOS_PIP_INDEX']='https://local.invalid'
            self.assertEqual(envcheck.pip_source([],absent,{})[-1],'https://local.invalid')
            os.environ['PIP_NO_INDEX']='1'
            self.assertEqual(envcheck.pip_source([],absent,{}),[])

    def test_pip_problem_or_readonly_fails_closed(self):
        with self.assertRaises(RuntimeError):self.probe({'requests'},fail=True)
        with self.assertRaises(RuntimeError):self.probe({'requests'},mode='Check')


@unittest.skipUnless(sys.platform=='win32','Requires PowerShell 5.1')
class Scheduler(unittest.TestCase):
    def test_ps51_empty_archive_missing_disabled_custom_and_repeated(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()/'member with space'
            repo=home/'我的安装'
            script=repo/'ops/windows/team_runtime.ps1'
            script.parent.mkdir(parents=True)
            shutil.copy2(OPS/'windows/team_runtime.ps1',script)
            (repo/'spaces/me/kb').mkdir(parents=True)
            for f in ['collect_ai_chats.py','run_job.py']:
                (repo/'ops'/f).write_text('raise RuntimeError("collector must not run")')
            # Actual imports/pip are covered separately. No network for unit tests.
            (repo/'ops/member_env.py').write_text('import sys;sys.exit(0)')
            venv.EnvBuilder(with_pip=False).create(str(home/'.agentos/venv'))
            harness=home/'mock.ps1'
            harness.write_text(PS,encoding='utf-8-sig')
            env=dict(os.environ,USERPROFILE=str(home),LOCALAPPDATA=str(home/'local'),HOME=str(home),
                     PSModuleAnalysisCachePath=str(home/'psmodulecache'))
            result=sp.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                           '-File',str(harness),str(script)],env=env,cwd=home,timeout=90,
                          stdin=sp.DEVNULL,capture_output=True)
            self.assertEqual(result.returncode,0,(result.stdout[-400:],result.stderr[-900:]))
            self.assertIn(b'REGISTERED ONCE',result.stdout)
            self.assertTrue((repo/'spaces/me/raw/ai').is_dir())
            self.assertEqual(list((repo/'spaces/me/raw/ai').iterdir()),[])


PS=r"""
param($helper)
$ErrorActionPreference='Stop'
$global:count=0
$global:record=$null
function Get-ScheduledTask {param($TaskPath,$ErrorAction) return $global:record}
function New-ScheduledTaskTrigger {
    param([switch]$Daily,[switch]$Once,$At,$RepetitionInterval,$RepetitionDuration)
    if($Once -and $RepetitionInterval.TotalMinutes -ne 10){throw 'wrong interval'}
    [pscustomobject]@{Repetition=[pscustomobject]@{Interval='PT10M'}; Enabled=$true}
}
function New-ScheduledTaskAction {
    param($Execute,$Argument,$WorkingDirectory)
    [pscustomobject]@{Execute=$Execute;Arguments=$Argument;WorkingDirectory=$WorkingDirectory}
}
function New-ScheduledTaskSettingsSet {
    param([switch]$AllowStartIfOnBatteries,[switch]$DontStopIfGoingOnBatteries,[switch]$StartWhenAvailable,$MultipleInstances,$ExecutionTimeLimit)
    [pscustomobject]@{Enabled=$true}
}
function New-ScheduledTaskPrincipal {param($UserId,$LogonType,$RunLevel) if($RunLevel -ne 'Limited'){throw 'privileged'};return $UserId}
function Register-ScheduledTask {
    param($TaskPath,$TaskName,$Action,$Trigger,$Principal,$Settings,$ErrorAction)
    if ($TaskName -cne 'AgentOS-collect-ai' -or $TaskPath -ne '\'){throw 'unexpected registration'}
    $global:record=[pscustomobject]@{TaskName=$TaskName; Actions=@($Action);Triggers=@($Trigger);Settings=$Settings;State='Ready'}
    $global:count++
}
& $helper -Mode Update
& $helper -Mode Setup
& $helper -Mode Check
$global:record.State='Disabled'
& $helper -Mode Update
$global:record.State='Ready'
$global:record.Actions[0].Arguments='other'
$blocked=$false
try {& $helper -Mode Update} catch {$blocked=$true}
if (!$blocked -or $global:count -ne 1){throw 'overwrote custom task'}
$global:record=$null
$blocked=$false
try {& $helper -Mode Check} catch {$blocked=$true}
if (!$blocked -or $global:count -ne 1){throw 'check changed scheduler'}
Write-Host 'REGISTERED ONCE'
"""

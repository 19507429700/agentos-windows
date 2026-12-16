"""Report task states only to the authenticated member's deployment."""
import json
import os
from pathlib import Path
import subprocess
from .sync_client import request

def snapshot():
    ps=Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    helper=Path(__file__).resolve().parents[1]/'windows/team_tasks.ps1'
    raw=subprocess.run([str(ps),'-NoProfile','-ExecutionPolicy','Bypass','-File',str(helper),'-Action','Snapshot'],
                       check=True,capture_output=True,timeout=18,creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(raw.stdout)

def report(profile,result='status',failures=0,states=None):
    # Optional on older deployments. Reporting failures must never replay an upload.
    try:
        fields=snapshot() if states is None else states
        payload={'device':profile['device'],'result':result,'failures':failures}
        for key in ('scheduler','sharing','bridge'):
            value=fields.get(key)
            payload[key]=value if value in ('enabled','disabled','absent') else 'unknown'
        request(profile,'/api/sync/device-state',payload)
        return True
    except (ValueError,AttributeError,KeyError,OSError,RuntimeError,subprocess.SubprocessError):
        return False

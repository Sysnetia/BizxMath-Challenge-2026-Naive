"""Apply owner-only access to BIZMATH's dedicated local research directory."""
import os
import subprocess
from pathlib import Path


DB_NAME = "team/bizmath-research.sqlite3"


def secure_directory(directory):
    directory=Path(directory).absolute()
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if directory!=directory.resolve():
        raise ValueError("Research directory must be a real local directory")
    if os.name!="nt":
        directory.chmod(0o700)
        return
    # SID-based rules apply across localized editions. Set inheritance before creating the
    # database so WAL, SHM and temporary files are restricted from the moment they exist.
    command="""
$ErrorActionPreference='Stop'
$dir=Get-Item -LiteralPath $env:BIZMATH_PRIVATE_TARGET
$ids=@([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18','S-1-5-32-544')
$acl=[Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true,$false)
foreach($id in $ids){
 $sid=[Security.Principal.SecurityIdentifier]::new($id)
 $rule=[Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
 $acl.AddAccessRule($rule)
}
$dir.SetAccessControl($acl)
$saved=$dir.GetAccessControl()
if (!$saved.AreAccessRulesProtected) {throw 'Research directory ACL was not applied'}
"""
    subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",command],
                   env={**os.environ,"BIZMATH_PRIVATE_TARGET":str(directory)},check=True,
                   capture_output=True,timeout=25)

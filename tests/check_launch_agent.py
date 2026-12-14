"""The unattended startup recipe must find Homebrew FFmpeg without a login shell."""
import plistlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import venv

ROOT = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory(prefix="sermon launch ") as tmp:
    install = Path(tmp)
    home = install / "home"
    home.mkdir()
    for name in ("start.sh", "bridge.py", "latency_trace.py"):
        shutil.copy2(ROOT / name, install)
    venv.EnvBuilder(symlinks=True).create(install / ".venv")

    template = (ROOT / "com.church.sermon-translate.plist").read_text()
    agent = plistlib.loads(template.replace("__DIR__", tmp).encode())
    result = subprocess.run(
        [*agent["ProgramArguments"], "--help"],
        cwd=agent["WorkingDirectory"],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
             **agent.get("EnvironmentVariables", {})},
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=10,
    )
    assert "usage: bridge.py" in result.stdout, (
        f"The launcher did not reach the bridge (exit {result.returncode}):\n{result.stdout}"
    )
    print("ok: the LaunchAgent command reached bridge.py with a system-only PATH")

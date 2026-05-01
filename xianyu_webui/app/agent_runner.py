import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

from dotenv import dotenv_values


class AgentRunner:
    def __init__(self, webui_dir: Path, project_root: Path):
        self.webui_dir = webui_dir
        self.project_root = project_root
        self.log_path = webui_dir / "logs" / "agent.log"
        self.pid_path = webui_dir / "runtime" / "agent.pid"
        self._process: Optional[subprocess.Popen] = None
        self._started_at: Optional[float] = None
        self._lock = Lock()

    def _pid_from_file(self) -> Optional[int]:
        try:
            return int(self.pid_path.read_text(encoding="utf-8").strip())
        except Exception:
            return None

    def _pid_running(self, pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        except Exception:
            return False
        return self._pid_looks_like_agent(pid)

    def _pid_looks_like_agent(self, pid: int) -> bool:
        cmdline = self._pid_cmdline(pid)
        cmdline_lower = cmdline.lower()
        if "python" not in cmdline_lower or "main.py" not in cmdline_lower:
            return False

        expected_entry = str((self.project_root / "main.py").resolve()).lower()
        normalized_cmdline = cmdline_lower.replace("/", "\\")
        normalized_entry = expected_entry.replace("/", "\\")
        return normalized_entry in normalized_cmdline

    def _pid_cmdline(self, pid: int) -> str:
        try:
            return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode(
                "utf-8", "replace"
            )
        except Exception:
            pass

        if os.name != "nt":
            return ""

        commands = [
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine",
            ],
            ["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine", "/value"],
        ]
        for command in commands:
            try:
                output = subprocess.check_output(
                    command,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=3,
                )
            except Exception:
                continue
            if output:
                return output
        return ""

    def _current_pid(self) -> Optional[int]:
        if self._process and self._process.poll() is None:
            return self._process.pid
        pid = self._pid_from_file()
        if pid and self._pid_running(pid):
            return pid
        return None

    def status(self) -> Dict[str, object]:
        pid = self._current_pid()
        return {
            "running": pid is not None,
            "pid": pid,
            "started_at": self._started_at,
            "log_path": str(self.log_path),
        }

    def start(self) -> Dict[str, object]:
        with self._lock:
            current = self._current_pid()
            if current:
                return {"ok": True, "message": "机器人已经在运行", "status": self.status()}
            self._cleanup_pid()

            entry = self.project_root / "main.py"
            if not entry.exists():
                raise FileNotFoundError(f"未找到机器人入口: {entry}")
            env_file = self.webui_dir / ".env"
            if not env_file.exists():
                raise FileNotFoundError("未找到 xianyu_webui/.env，请先完成配置")

            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.pid_path.parent.mkdir(parents=True, exist_ok=True)
            log_file = self.log_path.open("a", encoding="utf-8")
            log_file.write(f"\n\n=== agent start {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
            log_file.flush()

            env = os.environ.copy()
            env.update(
                {
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONUNBUFFERED": "1",
                }
            )
            env.update({key: value or "" for key, value in dotenv_values(env_file).items()})
            self._process = subprocess.Popen(
                [sys.executable, str(entry)],
                cwd=str(self.webui_dir),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=env,
            )
            self._started_at = time.time()
            self.pid_path.write_text(str(self._process.pid), encoding="utf-8")
            return {"ok": True, "message": "机器人已启动", "status": self.status()}

    def stop(self) -> Dict[str, object]:
        with self._lock:
            pid = self._current_pid()
            if not pid:
                self._cleanup_pid()
                return {"ok": True, "message": "机器人未运行", "status": self.status()}

            if self._process and self._process.poll() is None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=5)
            else:
                os.kill(pid, signal.SIGTERM)

            self._cleanup_pid()
            self._process = None
            self._started_at = None
            return {"ok": True, "message": "机器人已停止", "status": self.status()}

    def restart(self) -> Dict[str, object]:
        self.stop()
        return self.start()

    def _cleanup_pid(self) -> None:
        try:
            self.pid_path.unlink()
        except FileNotFoundError:
            pass

    def tail_logs(self, lines: int = 200) -> Dict[str, object]:
        lines = max(20, min(lines, 1000))
        if not self.log_path.exists():
            return {"path": str(self.log_path), "content": "", "lines": lines}
        content_lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return {
            "path": str(self.log_path),
            "content": "\n".join(content_lines[-lines:]),
            "lines": lines,
        }

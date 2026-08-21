"""sglang server management — launch, health check, and lifecycle.

Provides utilities to:
  1. Launch a local sglang server with Qwen2.5-7B-Instruct
  2. Health-check a running server
  3. Graceful shutdown

Usage (CLI):
    # Launch server
    python -m recsys.serving.sglang_server start

    # Health check
    python -m recsys.serving.sglang_server health

    # Shutdown
    python -m recsys.serving.sglang_server stop

Usage (Python):
    from ev_charging.recsys.serving.sglang_server import SGLangServer

    server = SGLangServer()
    server.start()     # Launch in background
    server.health()    # Check health
    server.stop()      # Graceful shutdown
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
import yaml

logger = logging.getLogger(__name__)

# Module-level config path
_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
_DEFAULT_CONFIG = _CONFIG_DIR / "recsys.yaml"
_PID_FILE = Path(__file__).resolve().parent / ".sglang_server.pid"


def _load_server_config(config_path: Optional[Path] = None) -> dict:
    """Load server configuration from YAML."""
    path = config_path or _DEFAULT_CONFIG
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("llm", {})


# ---------------------------------------------------------------------------
# Server Manager
# ---------------------------------------------------------------------------


@dataclass
class ServerConfig:
    """sglang server configuration."""

    model: str = "Qwen/Qwen3.5-0.8B"
    host: str = "0.0.0.0"
    port: int = 30000
    tp_size: int = 1  # Tensor parallel size (multi-GPU; 1 for Apple Silicon)
    mem_fraction_static: float = 0.70  # Conservative for 16GB systems
    max_running_requests: int = 32  # Lower for small models
    log_level: str = "info"


class SGLangServer:
    """Manage a local sglang server process.

    Handles launch, health monitoring, and graceful shutdown.
    Stores PID in .sglang_server.pid for cross-session management.
    """

    def __init__(
        self,
        config: Optional[ServerConfig] = None,
        config_path: Optional[Path] = None,
    ):
        """Initialize server manager.

        Args:
            config: Explicit server config (overrides YAML)
            config_path: Path to recsys.yaml
        """
        if config:
            self._config = config
        else:
            yaml_cfg = _load_server_config(config_path)
            model = yaml_cfg.get("model", "Qwen/Qwen2.5-7B-Instruct")
            base_url = yaml_cfg.get("sglang_base_url", "http://localhost:30000")
            # Parse port from base_url
            port = 30000
            if ":" in base_url:
                try:
                    port = int(base_url.split(":")[-1].split("/")[0])
                except (ValueError, IndexError):
                    pass

            self._config = ServerConfig(model=model, port=port)

    @property
    def base_url(self) -> str:
        return f"http://{self._config.host}:{self._config.port}"

    @property
    def is_running(self) -> bool:
        """Check if a managed server process is running."""
        if not _PID_FILE.exists():
            return False
        try:
            pid = int(_PID_FILE.read_text().strip())
            os.kill(pid, 0)  # Signal 0 = check if process exists
            return True
        except (ValueError, ProcessLookupError, PermissionError):
            # Clean up stale PID file
            _PID_FILE.unlink(missing_ok=True)
            return False

    def health(self) -> bool:
        """Check if the sglang server is healthy and responding.

        Returns:
            True if server responds to /health endpoint
        """
        try:
            url = f"{self.base_url}/health"
            resp = requests.get(url, timeout=5.0)
            return resp.status_code == 200
        except (requests.ConnectionError, requests.Timeout):
            return False

    def wait_healthy(self, timeout: float = 120.0, interval: float = 3.0) -> bool:
        """Wait for server to become healthy.

        Args:
            timeout: Max wait time in seconds
            interval: Check interval in seconds

        Returns:
            True if server became healthy within timeout
        """
        start = time.time()
        while time.time() - start < timeout:
            if self.health():
                logger.info("sglang server is healthy at %s", self.base_url)
                return True
            time.sleep(interval)
        logger.error("sglang server failed to become healthy within %.0fs", timeout)
        return False

    def start(self, foreground: bool = False) -> bool:
        """Launch sglang server.

        Args:
            foreground: If True, run in foreground (blocking). If False, run as daemon.

        Returns:
            True if server started successfully
        """
        if self.is_running:
            logger.info("sglang server already running (PID from %s)", _PID_FILE)
            return True

        if self.health():
            logger.info("sglang server already healthy at %s", self.base_url)
            return True

        # Check if sglang is installed
        try:
            subprocess.run(
                [sys.executable, "-m", "sglang.launch_server", "--help"],
                capture_output=True, timeout=10,
            )
        except (subprocess.SubprocessError, FileNotFoundError):
            logger.error(
                "sglang not installed. Install with: pip install sglang[all]"
            )
            return False

        # Build launch command
        cmd = [
            sys.executable, "-m", "sglang.launch_server",
            "--model-path", self._config.model,
            "--host", self._config.host,
            "--port", str(self._config.port),
            "--tp", str(self._config.tp_size),
            "--mem-fraction-static", str(self._config.mem_fraction_static),
            "--max-running-requests", str(self._config.max_running_requests),
            "--log-level", self._config.log_level,
        ]

        logger.info("Launching sglang: %s", " ".join(cmd))

        if foreground:
            # Run in foreground — blocks until server exits
            process = subprocess.Popen(cmd)
            process.wait()
            return process.returncode == 0

        # Run as background daemon
        log_file = Path(__file__).resolve().parent / "sglang_server.log"
        with open(log_file, "w") as lf:
            process = subprocess.Popen(
                cmd,
                stdout=lf,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # Detach from parent
            )

        # Write PID file
        _PID_FILE.write_text(str(process.pid))
        logger.info("sglang server started (PID=%d, log=%s)", process.pid, log_file)

        # Wait for health
        return self.wait_healthy(timeout=120.0)

    def stop(self, timeout: float = 10.0) -> bool:
        """Gracefully stop the managed sglang server.

        Args:
            timeout: Max wait time for graceful shutdown

        Returns:
            True if server stopped successfully
        """
        if not _PID_FILE.exists():
            logger.info("No PID file found — server not managed by us")
            return True

        try:
            pid = int(_PID_FILE.read_text().strip())
        except ValueError:
            _PID_FILE.unlink(missing_ok=True)
            return True

        # Send SIGTERM for graceful shutdown
        try:
            os.kill(pid, signal.SIGTERM)
            logger.info("Sent SIGTERM to sglang server (PID=%d)", pid)
        except ProcessLookupError:
            _PID_FILE.unlink(missing_ok=True)
            return True

        # Wait for process to exit
        start = time.time()
        while time.time() - start < timeout:
            try:
                os.kill(pid, 0)
                time.sleep(0.5)
            except ProcessLookupError:
                _PID_FILE.unlink(missing_ok=True)
                logger.info("sglang server stopped")
                return True

        # Force kill
        try:
            os.kill(pid, signal.SIGKILL)
            logger.warning("Force-killed sglang server (PID=%d)", pid)
        except ProcessLookupError:
            pass

        _PID_FILE.unlink(missing_ok=True)
        return True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main():
    """CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="sglang server manager")
    subparsers = parser.add_subparsers(dest="command", help="Command")

    # start
    start_parser = subparsers.add_parser("start", help="Launch sglang server")
    start_parser.add_argument("--foreground", action="store_true", help="Run in foreground")
    start_parser.add_argument("--model", type=str, help="Model path")
    start_parser.add_argument("--port", type=int, help="Port number")

    # health
    subparsers.add_parser("health", help="Check server health")

    # stop
    subparsers.add_parser("stop", help="Stop managed server")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    # Build config from args
    config_kwargs = {}
    if hasattr(args, "model") and args.model:
        config_kwargs["model"] = args.model
    if hasattr(args, "port") and args.port:
        config_kwargs["port"] = args.port
    config = ServerConfig(**config_kwargs) if config_kwargs else None

    server = SGLangServer(config=config)

    if args.command == "start":
        success = server.start(foreground=getattr(args, "foreground", False))
        sys.exit(0 if success else 1)

    elif args.command == "health":
        healthy = server.health()
        print(f"{'HEALTHY' if healthy else 'UNHEALTHY'} at {server.base_url}")
        sys.exit(0 if healthy else 1)

    elif args.command == "stop":
        success = server.stop()
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

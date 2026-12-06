#!/usr/bin/env python3
"""Start the two independent Lab 5 projects with Python 3.9 or later."""
import argparse
import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent


def wait_ready(process, url):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("A project stopped during startup. Read its error above.")
        try:
            with urlopen(url, timeout=0.3) as response:
                health = json.load(response)
                if health.get("component") == "schoolnote-api" and health.get("status") == "ok":
                    return
        except (URLError, OSError, ValueError):
            pass
        time.sleep(0.1)
    raise RuntimeError("The service did not become ready within 10 seconds.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-port", type=int, default=8000)
    parser.add_argument("--service-port", type=int, default=8001)
    args = parser.parse_args()
    if not (1 <= args.web_port <= 65535 and 1 <= args.service_port <= 65535):
        parser.error("Ports must be between 1 and 65535.")
    if args.web_port == args.service_port:
        parser.error("The two projects need different ports.")
    processes = []

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        service = subprocess.Popen([sys.executable, str(ROOT / "service/server.py"),
                                    "--port", str(args.service_port)], cwd=ROOT)
        processes.append(service)
        wait_ready(service, f"http://127.0.0.1:{args.service_port}/api/health")
        web = subprocess.Popen([sys.executable, str(ROOT / "web_app/server.py"),
                                "--port", str(args.web_port),
                                "--service-port", str(args.service_port)], cwd=ROOT)
        processes.append(web)
        print(f"\nSchoolNote Lab 5\nPortal: http://127.0.0.1:{args.web_port}\n"
              f"API demonstration: http://127.0.0.1:{args.web_port}/api-demo\n"
              "Press Ctrl+C to stop both projects.\n", flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(0.25)
        raise RuntimeError("One project stopped. Read its error above and restart the demo.")
    except KeyboardInterrupt:
        print("\nStopping both projects.")
    except (OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in reversed(processes):
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

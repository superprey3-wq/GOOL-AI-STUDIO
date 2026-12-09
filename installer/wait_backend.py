import json
import time
from urllib.request import urlopen


def wait_backend(timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen("http://127.0.0.1:7860/", timeout=2) as response:
                data = json.load(response)
            if isinstance(data, dict) and data.get("name") == "AI Video Studio Backend" and data.get("status") == "running":
                return True
        except (OSError, ValueError):
            pass
        time.sleep(1)
    return False


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, default=90)
    ready = wait_backend(parser.parse_args().timeout)
    print("Backend ready" if ready else "Backend did not become ready; inspect backend console.")
    raise SystemExit(0 if ready else 1)

import os
import sys
from pathlib import Path

import uvicorn

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from xianyu_webui.app import main as web_main


if __name__ == "__main__":
    env_path = os.environ.get("WEBUI_TEST_ENV_PATH")
    if env_path:
        web_main.ENV_PATH = Path(env_path)
    web_main.login_attempts.clear()
    uvicorn.run(
        web_main.app,
        host=os.environ.get("WEBUI_TEST_HOST", "127.0.0.1"),
        port=int(os.environ.get("WEBUI_TEST_PORT", "18080")),
        log_level="warning",
    )

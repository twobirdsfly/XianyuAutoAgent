import getpass
import secrets
import sys
from pathlib import Path


WEBUI_DIR = Path(__file__).resolve().parents[1]
if str(WEBUI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBUI_DIR))

from app.auth import hash_password


def main() -> None:
    password = getpass.getpass("请输入 WebUI 管理员密码: ")
    confirm = getpass.getpass("请再次输入 WebUI 管理员密码: ")
    if not password:
        raise SystemExit("密码不能为空")
    if password != confirm:
        raise SystemExit("两次输入不一致")

    print("\n把下面两行写入 xianyu_webui/.env：\n")
    print(f"WEBUI_SECRET_KEY={secrets.token_urlsafe(48)}")
    print(f"WEBUI_ADMIN_PASSWORD_HASH={hash_password(password)}")


if __name__ == "__main__":
    main()


from pathlib import Path

from playwright.sync_api import expect, sync_playwright


BASE_URL = "http://127.0.0.1:18080"
ARTIFACT_DIR = Path("tests/artifacts")


def assert_no_layout_issues(page):
    issues = page.evaluate(
        """
        () => {
          const result = [];
          if (document.documentElement.scrollWidth > window.innerWidth + 1) {
            result.push(`horizontal overflow ${document.documentElement.scrollWidth} > ${window.innerWidth}`);
          }
          document.querySelectorAll('button:not([hidden])').forEach((button) => {
            const rect = button.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0 && rect.height < 34) {
              result.push(`button too short: ${button.textContent.trim()}`);
            }
          });
          document.querySelectorAll('input:not([type=hidden]), textarea, select').forEach((control) => {
            const rect = control.getBoundingClientRect();
            if (rect.width > 0 && rect.width < 64) {
              result.push(`control too narrow: ${control.id || control.name}`);
            }
          });
          return result;
        }
        """
    )
    assert issues == [], "; ".join(issues)


def login(page, password):
    page.goto(f"{BASE_URL}/login")
    page.wait_for_load_state("networkidle")
    page.locator("#username").fill("admin")
    page.locator("#password").fill(password)
    page.get_by_role("button", name="登录").click()


def run_desktop_flow(playwright):
    browser = playwright.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1366, "height": 900})
    page = context.new_page()

    page.goto(f"{BASE_URL}/")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", name="管理控制台登录")).to_be_visible()
    page.screenshot(path=str(ARTIFACT_DIR / "webui-login-desktop.png"), full_page=True)
    assert_no_layout_issues(page)

    login(page, "changepassword")
    expect(page.get_by_role("heading", name="修改默认密码")).to_be_visible()
    expect(page.locator("#password-form")).to_be_visible()
    blocked_status = page.evaluate("fetch('/api/config', {credentials: 'same-origin'}).then((r) => r.status)")
    assert blocked_status == 403
    page.screenshot(path=str(ARTIFACT_DIR / "webui-force-password-change.png"), full_page=True)

    page.locator("#current-password").fill("changepassword")
    page.locator("#new-password").fill("ui-test-password-123")
    page.locator("#confirm-password").fill("ui-test-password-123")
    page.get_by_role("button", name="修改密码并进入").click()
    page.wait_for_url(f"{BASE_URL}/")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", name="客服工作台")).to_be_visible()

    for label in ["会话", "关键词规则", "商品话术", "运行配置", "提示词", "记忆治理", "日志"]:
        page.get_by_role("button", name=label, exact=True).click()
        page.wait_for_timeout(250)
        assert_no_layout_issues(page)

    page.get_by_role("button", name="运行配置", exact=True).click()
    expect(page.get_by_role("heading", name="WebUI 安全")).to_be_visible()
    labels = page.locator("#config-form .config-field span").all_inner_texts()
    for label in [
        "会话密钥 *",
        "管理员用户名 *",
        "管理员密码哈希 *",
        "模型 API Key *",
        "闲鱼 Cookie *",
        "心跳超时秒数",
        "Token 重试间隔秒数",
        "Docker 主机端口",
    ]:
        assert label in labels
    page.screenshot(path=str(ARTIFACT_DIR / "webui-config-desktop.png"), full_page=True)

    context.close()
    browser.close()


def run_mobile_flow(playwright):
    browser = playwright.chromium.launch(headless=True)
    context = browser.new_context(
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
    )
    page = context.new_page()

    login(page, "ui-test-password-123")
    page.wait_for_url(f"{BASE_URL}/")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", name="客服工作台")).to_be_visible()
    page.get_by_role("button", name="运行配置", exact=True).click()
    expect(page.get_by_role("heading", name="WebUI 安全")).to_be_visible()
    assert_no_layout_issues(page)
    page.screenshot(path=str(ARTIFACT_DIR / "webui-config-mobile.png"), full_page=True)

    context.close()
    browser.close()


def main():
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        run_desktop_flow(playwright)
        run_mobile_flow(playwright)


if __name__ == "__main__":
    main()

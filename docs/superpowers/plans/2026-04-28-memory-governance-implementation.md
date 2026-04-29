# Memory Governance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a WebUI memory governance page that can search, preview, and physically clear a specific conversation's model memory by `chat_id`.

**Architecture:** Add a focused SQLite service module for memory search/detail/delete/audit behavior, expose it through authenticated FastAPI endpoints, then add a static WebUI view that calls those endpoints. The emergency delete path uses one SQLite transaction and deletes only `messages` and `chat_bargain_counts`.

**Tech Stack:** Python stdlib `sqlite3`, FastAPI, existing CSRF/session dependencies, static HTML/CSS/vanilla JavaScript, `unittest`.

---

### Task 1: SQLite Memory Service

**Files:**
- Create: `xianyu_webui/app/memory_store.py`
- Test: `tests/test_memory_store.py`

- [ ] Write `unittest` coverage for search, detail, physical deletion, item preservation, and audit metadata.
- [ ] Run `python -m unittest tests.test_memory_store -v` and confirm the new tests fail because `memory_store` does not exist.
- [ ] Implement `search_conversations`, `get_conversation_detail`, `delete_conversation_memory`, and `list_audit_events`.
- [ ] Run `python -m unittest tests.test_memory_store -v` and confirm the tests pass.

### Task 2: FastAPI Endpoints

**Files:**
- Modify: `xianyu_webui/app/main.py`

- [ ] Add `CHAT_DB_PATH = WEBUI_DIR / "data" / "chat_history.db"`.
- [ ] Import `memory_store`.
- [ ] Add endpoints:
  - `GET /api/memory/conversations`
  - `GET /api/memory/conversations/{chat_id}`
  - `DELETE /api/memory/conversations/{chat_id}`
  - `GET /api/memory/audit`
- [ ] Reuse existing `require_session` and `require_csrf` dependencies.
- [ ] Return 404 for unknown `chat_id`.
- [ ] Run `python -m py_compile xianyu_webui/app/main.py xianyu_webui/app/memory_store.py`.

### Task 3: WebUI View

**Files:**
- Modify: `xianyu_webui/static/index.html`
- Modify: `xianyu_webui/static/app.js`
- Modify: `xianyu_webui/static/styles.css`

- [ ] Add a `记忆治理` nav item and view section.
- [ ] Add emergency `chat_id` lookup, search input, result list, summary, message preview, audit list, and danger delete button.
- [ ] Render all message/search data with HTML escaping or `textContent` to avoid stored XSS.
- [ ] Use a native confirmation dialog before `DELETE`.
- [ ] Refresh summary, search results, status, and audit after deletion.

### Task 4: Verification

**Files:**
- No new production files.

- [ ] Run `python -m unittest tests.test_memory_store -v`.
- [ ] Run `python -m py_compile xianyu_webui/app/main.py xianyu_webui/app/memory_store.py`.
- [ ] Start the WebUI locally with `uvicorn app.main:app --host 127.0.0.1 --port 8080` from `xianyu_webui`.
- [ ] Use browser testing to verify the `记忆治理` page renders and the JavaScript has no startup errors.

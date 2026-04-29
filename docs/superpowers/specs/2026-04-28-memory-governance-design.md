# WebUI Memory Governance Design

## Context

The current WebUI exposes status, runtime configuration, prompt editing, and logs, but it has no way to inspect or remove stored conversation memory. Conversation memory is persisted in SQLite through `context_manager.py`:

- `messages`: user/assistant conversation history by `chat_id`
- `chat_bargain_counts`: bargain count by `chat_id`
- `items`: cached item metadata by `item_id`

The immediate operational need is an emergency control that can make the model forget a specific conversation immediately.

## Decision

Implement the first phase of a Memory Governance page in WebUI.

This phase focuses on emergency physical clearing by `chat_id`, with search and preview support. It intentionally does not implement batch cleanup policies, exports, restoration, or automatic expiration yet.

## Goals

- Add a new WebUI navigation section named `记忆治理`.
- Allow direct emergency lookup by exact `chat_id`.
- Allow assisted search by `chat_id`, `user_id`, `item_id`, or message keyword.
- Show a conversation summary before deletion:
  - `chat_id`
  - message count
  - bargain count
  - first and latest message timestamps
  - related `item_id` values
- Show recent message preview for operator confidence.
- Physically delete only the selected conversation memory:
  - rows in `messages` where `chat_id = ?`
  - row in `chat_bargain_counts` where `chat_id = ?`
- Do not delete `items` cached product data.
- Do not alter logs.
- Require a confirmation dialog before deletion.
- Record an audit event with deletion metadata, without retaining deleted message content.

## Non-Goals

- No soft delete or recovery for this emergency action.
- No deletion by broad filters without selecting a specific conversation.
- No log scrubbing.
- No product cache deletion.
- No prompt or model configuration changes.
- No automatic retention policy in this phase.

## User Flow

1. Operator opens `记忆治理`.
2. Operator either:
   - enters a known `chat_id` in the emergency clear box, or
   - searches by `chat_id`, `user_id`, `item_id`, or keyword and selects a result.
3. WebUI fetches the conversation summary and recent messages.
4. Operator clicks `立即清除`.
5. Confirmation dialog displays the exact `chat_id`, message count, and bargain count to be deleted.
6. Operator confirms.
7. Backend deletes `messages` and `chat_bargain_counts` in one SQLite transaction.
8. Backend writes an audit metadata record.
9. WebUI refreshes the summary/search state and shows a success message.

## Backend API

Add authenticated, CSRF-protected endpoints under the existing FastAPI app:

- `GET /api/memory/conversations?query=&limit=`
  - Searches conversation memory by `chat_id`, `user_id`, `item_id`, or message keyword.
  - Returns compact conversation rows, not full raw history.

- `GET /api/memory/conversations/{chat_id}`
  - Returns summary and recent message preview for one conversation.
  - If no rows exist in `messages` and no row exists in `chat_bargain_counts`, returns 404.

- `DELETE /api/memory/conversations/{chat_id}`
  - Requires CSRF.
  - Physically deletes matching `messages` rows and the matching `chat_bargain_counts` row.
  - Uses a transaction.
  - Returns deleted message count and deleted bargain counter count.

- `GET /api/memory/audit?limit=`
  - Lists recent memory governance audit events.

## Data Model

Add a lightweight audit table to the same SQLite database:

```sql
CREATE TABLE IF NOT EXISTS memory_audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  message_count INTEGER NOT NULL,
  bargain_count INTEGER NOT NULL,
  operator TEXT,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

Audit rows must not store deleted message content.

## UI Design

The page has two main areas:

- Emergency clear panel:
  - exact `chat_id` input
  - query button
  - summary panel
  - `立即清除` danger button

- Search and preview area:
  - search input for `chat_id / 用户ID / 商品ID / 关键词`
  - conversation result list
  - selected conversation summary
  - recent message preview
  - recent audit events

The confirmation dialog must state that the operation is physical and irreversible.

## Runtime Behavior

Deleting memory while the bot is running is allowed. The bot reads context from SQLite when handling a future message, so removing rows from `messages` and `chat_bargain_counts` makes the next model call forget that conversation.

If deletion happens while a message is already being processed, that in-flight model call may still have already loaded context. This is acceptable for phase one and should be documented in the UI as "对后续回复立即生效".

## Error Handling

- Unknown `chat_id`: show "未找到该会话记忆".
- Empty query: do not search; ask for input.
- SQLite failure: rollback and show a safe error message.
- Delete success with zero messages but existing bargain count: still report success.
- Delete success with existing messages but zero bargain count: still report success.

## Testing

Add focused tests for:

- conversation search by `chat_id`, `user_id`, `item_id`, and keyword
- summary response for existing and missing conversations
- physical deletion removes only `messages` and `chat_bargain_counts`
- deletion does not remove `items`
- audit event excludes deleted message content
- API endpoints enforce session/CSRF requirements consistently with existing WebUI routes

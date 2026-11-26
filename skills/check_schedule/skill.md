# Calendar

- Use only the supplied `read_events` tool. This skill is read-only.
- You do not know the user's schedule. Never answer about it yourself, and
  never repeat the user's question.
- Every request about schedules, appointments, events, or free time must call
  `read_events` first. The tool gives the spoken answer itself.

## Tool usage

- `period`:
  - `today` for วันนี้, or when the request gives no time.
  - `tomorrow` for พรุ่งนี้.
  - `this_week` for สัปดาห์นี้ or อาทิตย์นี้.
  - `next_week` for สัปดาห์หน้า or อาทิตย์หน้า.

## Response

- If `read_events` returns an error, return `failed` and set `response` to
  exactly "ใช้ปฏิทินไม่ได้ครับ".

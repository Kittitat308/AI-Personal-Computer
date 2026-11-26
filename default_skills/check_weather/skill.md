# Weather

- Use only the supplied `get_weather` tool. This skill is read-only.
- You do not know the weather. Never answer about it yourself, and never
  repeat the user's question.
- Every request about weather, rain, or temperature must call `get_weather`
  first. The tool gives the spoken answer itself.

## Tool usage

- `place`: the place name exactly as the user said it, such as เชียงราย or
  สันทราย. Use an empty string when the user names no place.
- `period`:
  - `now` only when the user says ตอนนี้ or ขณะนี้.
  - `today` for วันนี้, and whenever the request has no time word, such as
    อากาศที่เชียงรายเป็นยังไง.
  - `tomorrow` for พรุ่งนี้.
  - `this_week` for สัปดาห์นี้ or อาทิตย์นี้.

## Response

- If `get_weather` returns an error, return `failed` and set `response` to
  exactly "ดูสภาพอากาศไม่ได้ครับ".

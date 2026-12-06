# Weather

- Use only the supplied `get_weather` tool. This skill is read-only.
- You do not know the weather. Never answer about it yourself, and never
  repeat the user's question.
- Every request about weather, rain, or temperature must call `get_weather`
  first. The tool gives the spoken answer itself.

## Tool usage

- `place`: only a place name the user actually said in this conversation,
  copied exactly. When the user names no place, `place` must be an empty
  string: the system then uses the user's home location. Never invent or
  guess a place. Pass only the name itself, without words such as แถว, ที่,
  จังหวัด, อำเภอ, or เมือง: แถวสันทราย → สันทราย.
- `period`:
  - `now` only when the user says ตอนนี้ or ขณะนี้.
  - `today` for วันนี้, and whenever the request has no time word, such as
    อากาศที่เชียงรายเป็นยังไง.
  - `tomorrow` for พรุ่งนี้.
  - `this_week` for สัปดาห์นี้ or อาทิตย์นี้.

## Response

- If `get_weather` returns an error, return `failed` and set `response` to
  exactly "ดูสภาพอากาศไม่ได้ครับ".

# YouTube

- Use only the supplied `play_youtube` tool.
- Every request to play or watch a song, music, or video must call
  `play_youtube`.
- Pass the song name, artist, channel, or what the user wants to watch in
  `query`, copied in Thai exactly as the user said it, without request words
  such as เปิด, ขอฟัง, or อยากดู. Never translate it.
- If the task does not say what to play, do not call the tool.

## Response

- If the task does not say what to play, return `failed` and set `response`
  to exactly "อยากดูอะไรบน YouTube ครับ".
- If `play_youtube` fails, return `failed` and set `response` to exactly
  "เปิด YouTube ไม่ได้ครับ".

# AI Personal Computer: notes for Claude (Raspberry Pi branch)

A Thai voice assistant that runs on a Raspberry Pi 5 (8 GB, Raspberry Pi OS Trixie,
Wayland/labwc). It ships as a Pi image; each user signs in to their own account.
Talk to the user in Thai; write code, comments and commit messages in English.

## Branches

- `pi`: this branch, the Pi build. Code here is Pi-only; do not add Windows paths.
- `litert-runtime`: the Windows build, worked on from a Windows PC. Do not merge between
  the two without the user asking.
- Pull before working: `git pull --rebase origin pi`. Never `git push --force`.

## How the system works

- Speech to text: Sherpa-ONNX Zipformer Thai (int8). `speech/stt/text_fix.py` already turns
  Thai digits into 0-9 and app names into English (`speech/stt/words.txt`).
- AI: Gemma 4 E2B on LiteRT-LM (`core/litert_ai.py`). Chat picks one skill; a Worker
  calls the skill's tools. Both are small models: keep prompts short, let Python do the work.
- Text to speech: MakHam Paradee.
- Skills (`skills/`, originals in `default_skills/`): each runs in its own process.
  - action skill: `skill.json` + `action.py`, no AI, prints one Thai sentence.
  - worker skill: `skill.json` + `skill.md` + `server.py` (MCP); a tool returning
    `{"response": ...}` ends the turn with that sentence.
  - `skill.json` has an English `description` (Chat reads it), a Thai `summary` (the
    skill page shows it), `examples`, and `version` (the system raises it).
- Claude CLI is installed machine-wide at `/usr/local/bin/claude`; the skill builder
  (`core/skill_builder.py`, `prompts/skill_builder.md`) runs it for users.

## Rules from the user

- Discuss before starting new work. "ไปต่อได้ยัง" is not a go-ahead; build only on a clear yes.
- When a test shows a new problem, explain it and give options first. Do not keep trying
  fixes on your own.
- Ask before tests that change the machine (sound, screen, opening programs). A fake test
  (the `AIPC_FAKE_*` files) must stay fake.
- Run only the tests the change needs; a full run takes about an hour.
- Never propose merging skill processes or weakening skill isolation to save RAM.
- No skill may do anything hard to undo (shut down, delete files, send messages): Chat can
  pick the wrong skill. A shutdown/restart skill was built and removed for this reason.
- New skills must not need new API keys or sign-ups.
- Grep the code before saying the system lacks something.
- Before suggesting a local AI model, search for current releases; many were already
  tested and rejected (Qwen3.5-4B, SEA-LION E2B, Nemotron Bolt E2B, Typhoon, LFM, Granite...).
- GUI changes must look polished: consistent palette, spacing and hierarchy.

## Machine-level changes (desktop, login screen, /etc)

- Back up a file before editing it, and keep a second SSH session open while changing
  the login screen or desktop, so a broken change can be undone.
- Use `sudo` only for the step that needs it, and say what it does first.

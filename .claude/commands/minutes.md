---
description: Turn a sponsor meeting transcript into minutes, add it to meetings/, commit and push
argument-hint: <path to transcript file> [topic]
---

Create meeting minutes for a capstone sponsor meeting from this transcript: $ARGUMENTS

1. Read the transcript in full. It may be bilingual (English line followed by a Chinese translation). Use the English as the source of truth.
2. Write the minutes in English, matching the style of `meetings/sponsor/2026-09-28-kickoff.md` (the user's own writing) and the structure of `meetings/TEMPLATE.md`:
   - Title: `## <Nth> Capstone Meeting Summary`, numbered after the last row in `meetings/README.md`.
   - A concise summary: short paragraphs plus bullets, a few `###` sections by topic, ending with `### Logistics and Next Steps`.
   - Refer to people by role (e.g. "the project coordinator", "a student"), not by name.
   - Stay concise; don't invent anything not in the transcript.
3. Save to `meetings/sponsor/YYYY-MM-DD-<short-topic>.md` (date from the transcript timestamps) and add a row to the table in `meetings/README.md`.
4. Do not commit the raw transcript.
5. Show me the minutes, then commit with message `Add sponsor meeting minutes YYYY-MM-DD` and push to origin.

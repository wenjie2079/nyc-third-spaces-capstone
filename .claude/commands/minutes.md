---
description: Turn a sponsor meeting transcript into minutes, add it to meetings/, commit and push
argument-hint: <path to transcript file> [topic]
---

Create meeting minutes for a capstone sponsor meeting from this transcript: $ARGUMENTS

1. Read the transcript in full. It may be bilingual (English line followed by a Chinese translation). Use the English as the source of truth.
2. Write the minutes in English following `meetings/TEMPLATE.md`, matching the style of the existing files in `meetings/sponsor/`. Number the meeting after the last row in `meetings/README.md`. Capture decisions, action items (owner + due date), and open questions accurately; don't invent anything not in the transcript. Flag uncertain names or details.
3. Save to `meetings/sponsor/YYYY-MM-DD-<short-topic>.md` (date from the transcript timestamps) and add a row to the table in `meetings/README.md`.
4. Do not commit the raw transcript.
5. Show me a short summary of the minutes, then commit with message `Add sponsor meeting minutes YYYY-MM-DD` and push to origin.

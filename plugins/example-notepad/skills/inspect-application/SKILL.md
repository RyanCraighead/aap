---
name: inspect-application
description: Safely inspect the selected Notepad process without modifying its document.
---

# Inspect the Notepad application

Use this skill when the user asks whether a projected Notepad instance is running or requests basic process diagnostics.

1. Confirm that the active app binding points to the intended Notepad process.
2. Request the `example.notepad.inspect` capability with no parameters.
3. Display the complete capability and one-use grant to the user.
4. Execute only after a valid grant is available.
5. Report process state and resource use from the returned `ActionResult`.
6. Do not infer or claim document content from process metadata.
7. Verify that `process_alive` is true before describing the app as available.

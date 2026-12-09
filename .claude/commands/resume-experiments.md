# Resume daily experiment cron

Re-create the daily experiment cron that fires every day at 3:17 PM IST (09:47 UTC).
Run this command any time you reopen the session and need to restart the cron.

Steps:
1. Tell the user which experiment is currently active and how many days it has been running (read experiments/config.json)
2. Show the latest summary from experiments/today_output.json if it exists
3. Re-create the cron with CronCreate using cron expression "17 15 * * *" and the full prompt below (copy it exactly):

---
CRON PROMPT (use this verbatim as the `prompt` parameter for CronCreate):

[DAILY HIMYM EXPERIMENT CRON — C:\Users\rohit\Desktop\shortGen_HIMYM]

Run the daily experiment cycle:

STEP 1 — Run analytics:
  cd C:\Users\rohit\Desktop\shortGen_HIMYM
  python experiments\daily_experiment.py

STEP 2 — Read experiments\today_output.json

STEP 3 — Act on the result:
  - If action == "none": report the summary and stop (no code change needed yet)
  - If action starts with "conclude_success": keep the current code change, log the win, then start the next experiment (apply the first "queued" experiment's code change to its file, update experiments/config.json to set that experiment's "started" to today and status to "active", set the previous one's status to "concluded_success")
  - If action starts with "conclude_failure": revert the current experiment's change using its "revert_if_fail" value in config.json, then start the next experiment the same way
  - For EXP-002 (Robin priority): In src/analyzer.py, in the CHARACTER PRIORITY section, swap Robin to be listed before Barney as first priority
  - For EXP-003 (hook question format): In src/analyzer.py, change the hook_text rule to: "hook_text: 3-8 words, phrased as a question or teaser WITHOUT giving away the punchline (e.g. 'COULD HE ACTUALLY PULL THIS OFF?', 'DID BARNEY JUST GET CAUGHT?', 'WHY IS SHE RUNNING AWAY?')"
  - For EXP-004 (caption Y pos): In src/captioner.py, change _Y_POS from 1150 to 1300
  - For EXP-005 (font size): In src/captioner.py, change _FONT_SIZE from 52 to 60
  - For EXP-006 (title no series tag): In src/analyzer.py _YT_PROMPT, change the title rule to drop "| Series Display Name" — keep only "SxEx" at the end

STEP 4 — If any file was changed:
  git add -A
  git commit with a message explaining what experiment concluded/started and why
  gh auth switch --user rg-incognito1 && git push standby master
  gh auth switch --user Rohit-Gande && git push standby2 master
  gh auth switch --user rg-incognito && git push origin master

STEP 5 — Append to experiments\today_output.json under key "cron_action_taken" what you actually did

STEP 6 — Report 3-4 sentences: what the data showed today (numbers), what you changed if anything, and what the next milestone is (how many more mature videos needed before the current experiment concludes).

Also: if the top_gainers_24h in today_output.json shows any video gaining 500+ views in 24h, flag that video — it may be getting algorithm push and worth noting.
---

4. Confirm to the user: "Cron restarted — fires daily at 3:17 PM IST. Next run: [next fire time from CronCreate result]."

# Decisions
- **001 Python + one dependency.** Pure Python (pypdf) installs anywhere with one command. Rust would be faster but slower to get right tonight.
- **002 No AI.** An exact search is faster, explains itself, and cannot make names up.
- **003 Polling, not OS hooks.** Same behaviour on every system; only new names are examined, so idle cost is one directory listing.
- **004 Hourly job** uses the durable cloud scheduler bound to this session, `CRON_TZ=America/Los_Angeles 51 1-7 * * *`.
- **005 State notes are committed** (except run.lock) because the build container is temporary.
- **006 Take a Hint dropped** at the user's request. Code removed in a normal commit; history was not rewritten. Decisions 001-003 applied to that project only.

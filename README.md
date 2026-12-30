# clean-your-shit

I had 123 Claude Code skills. In 90 days I had used 45.

This skill goes through your setup and shows you three things:

- **The pile**: skills with no recorded use.
- **Twins**: two skills that would answer the same request.
- **Fights**: two instructions Claude cannot obey at once, quoted word for word.

You pick what goes. It hides those skills from Claude and deletes nothing.

![The report: used skills lined up on a shelf, unused ones in a yellow pile](docs/screenshot.png)

*This setup is invented. Yours is probably worse.*

## Install

```bash
npx skills add ManuFrauca/clean-your-shit
```

You need Python 3.9 or later. There is nothing else to install.

## Use

```
/clean-your-shit                      review everything, change nothing
/clean-your-shit park slides asdf     hide the skills you name
/clean-your-shit undo                 bring the last batch back
```

The review ends in a local page. Click the labels you want gone and it writes the `park` command for you.

## How it works

1. A script counts how often each skill was used, from the session history on your computer.
2. Claude reads the skill descriptions, your `CLAUDE.md` and your eight most used skills, and looks for twins and fights.
3. The script checks Claude's work: a skill that does not exist or a quote that is not in the file is rejected.
4. `park` sets the skill to `user-invocable-only` in `settings.json`. Claude stops seeing it, and you can still call it with `/name`.

The skill hides itself from Claude's list too. It would be embarrassing otherwise.

## Good to know

- **Unused does not mean useless.** You may need that contract skill once a year.
- **It only knows your recent history.** Claude Code deletes old sessions, after 30 days by default. With less than 14 days it calls nothing unused.
- **It cannot see every use.** Skills injected by a hook leave no trace.
- **Plugins go whole.** Claude Code cannot hide one skill of a plugin, so it offers a plugin only when none of its skills was used and it brings nothing else.
- **Undo puts the values back**, not the spacing: `settings.json` comes out indented with two spaces.
- **It skips** project skills, slash commands and skills synced from claude.ai.
- **The transcript format is not documented** and may change. If the counts look wrong, open an issue.
- **Privacy.** The script sends nothing anywhere. Claude reads your instructions and skill descriptions to compare them, as it does in any session. The report contains your skill names and quotes, so look at it before you share a screenshot.

Claude Code already has `/skill-doctor` for unused skills and `/doctor prompt-audit` for conflicting instructions. This one adds twins, one page to pick from, and undo.

## Test

```bash
python3 tests/test_clean.py
```

MIT licensed.

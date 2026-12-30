<p align="center">
  <img src="docs/banner.png" alt="clean your shit. You have 52 skills. You used 13." width="100%">
</p>

# clean-your-shit

A Claude Code skill that goes through your other skills and helps you put away the ones you do not need.

I had 123 skills. In 90 days I had used 45.

```bash
npx skills add ManuFrauca/clean-your-shit
```

Then type `/clean-your-shit` in Claude Code. The review changes nothing, and nothing ever gets deleted.

## The pile

Your skills, sorted into used and not used. Click what you want gone and the page writes the command for you.

![The report. Used skills stand on a green shelf with their number of uses. Unused ones lie in a yellow pile, three of them picked.](docs/screenshot.png)

## Twins and fights

**Twins** are two skills that would answer the same request. **Fights** are two instructions Claude cannot obey at once, quoted word for word.

![Two pairs of twin skills with the one to keep, and two pairs of instructions that contradict each other.](docs/twins-and-fights.png)

*The setup in these pictures is invented. Yours is probably worse.*

## Commands

| Type | What happens |
|---|---|
| `/clean-your-shit` | Reviews everything and changes nothing |
| `/clean-your-shit park slides asdf` | Hides the skills you name from Claude |
| `/clean-your-shit undo` | Brings the last batch back |

You can still call a parked skill yourself with `/name`. You need Python 3.9 or later, and nothing else.

## How it works

1. A script counts how often each skill was used, from the session history on your computer.
2. Claude reads the skill descriptions, your `CLAUDE.md` and your eight most used skills, and looks for twins and fights.
3. The script checks Claude's work: a skill that does not exist or a quote that is not in the file is rejected.
4. `park` sets the skill to `user-invocable-only` in `settings.json`, so Claude stops seeing it.

This skill hides itself from Claude's list too. It would be embarrassing otherwise.

## Good to know

- **Unused does not mean useless.** You may need that contract skill once a year.
- **Privacy.** The script sends nothing anywhere. Claude reads your instructions and skill descriptions to compare them, as it does in any session. The report contains your skill names and quotes, so look at it before you share a screenshot.
- **It only knows your recent history.** Claude Code deletes old sessions, after 30 days by default. With less than 14 days it calls nothing unused.

<details>
<summary>Limits</summary>

- **It cannot see every use.** Skills injected by a hook leave no trace.
- **Plugins go whole.** Claude Code cannot hide one skill of a plugin, so it offers a plugin only when none of its skills was used and it brings nothing else.
- **Undo puts the values back**, not the spacing: `settings.json` comes out indented with two spaces.
- **It skips** project skills, slash commands and skills synced from claude.ai.
- **The transcript format is not documented** and may change. If the counts look wrong, open an issue.
- **Tested on macOS only.**

</details>

<details>
<summary>Doesn't Claude Code do this already?</summary>

Partly. `/skill-doctor` finds unused skills and `/doctor prompt-audit` finds conflicting instructions. This one adds twins, one page to pick from, and undo.

</details>

## Tests

```bash
python3 tests/test_clean.py
```

[MIT](LICENSE)

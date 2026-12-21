# Build guide: neofetch-style GitHub profile card

## How it works
GitHub READMEs can't run scripts, but they can show images. So a Python script draws the card as an SVG, and GitHub Actions redraws and commits it once a day.

    today.py -> GitHub API + your avatar -> dark_mode.svg / light_mode.svg -> README.md

## Files
| File | Job |
|---|---|
| `today.py` | Fetches stats and draws both SVGs |
| `README.md` | Picks the SVG that matches the viewer's theme |
| `.github/workflows/profile-readme.yml` | Runs the script daily |

## 1. Install
Unzip `soroush-readme.zip` over your clone (this replaces README.md and the old workflow):

    git clone https://github.com/Soroush-Eghdami/Soroush-Eghdami
    cd Soroush-Eghdami
    unzip -o /path/to/soroush-readme.zip

## 2. Personalize (in `today.py`)
- `INFO`: the rows of the card. Check OS, IDE and hobbies.
- `BIRTHDAY`: for example `dt.date(YYYY, M, D)`. It turns Uptime into years, months and days. It will be publicly visible in the code.
- `THEMES`: colors.
- Portrait: add `photo.jpg` to use a picture other than your avatar. A clear face on a plain background works best. The file will be public.

## 3. Generate your avatar art and test
`today.py` turns your GitHub profile picture into ASCII art. Make sure there is no `photo.jpg` in the folder, since it takes priority over the avatar.

    python -m venv .venv
    source .venv/bin/activate      # Windows: .venv\Scripts\activate
    pip install pillow
    python today.py
    xdg-open dark_mode.svg         # Windows: start dark_mode.svg

Check `light_mode.svg` too. Without a `TOKEN`, stats show as `...`, which is expected. If you see the "SE" letters, the download failed: read the warning, or save your picture as `photo.jpg`.

### If the face is hard to recognize
In `ascii_art()`, change one thing at a time and rerun:
- `cutoff=2`: raise it (try 5) for more contrast.
- `ramp = " .:-=+*#%@"`: the characters, from empty to dense.
- A tighter crop works better than a busy background: save a cropped copy as `photo.jpg`.
- `cols` and `rows`: detail. Going above 40 columns at this font size can overlap the text.

The daily Action redraws the art, so a new profile picture shows up on its next run.

## 4. Token
Your old workflow used a secret called `STATS_TOKEN`, and the new one reuses it. If it's missing or expired:
1. GitHub -> Settings -> Developer settings -> Personal access tokens (classic).
2. Scopes: `read:user`. Add `repo` only if private repos should count in the totals.
3. Repo -> Settings -> Secrets and variables -> Actions -> save it as `STATS_TOKEN`.

Never put the token in a file.

## 5. Publish

    git add README.md today.py dark_mode.svg light_mode.svg .github
    git commit -m "Add neofetch profile card"
    git push

Then check the Actions tab. The push starts "Update profile card", which fills in the stats and portrait. Run `git pull` before your next edit, because the bot commits too.

## 6. Clean up (optional)
The `profile/` folder is no longer used: `git rm -r profile`.

## Build it yourself, in order
1. Write an SVG with one line of `<text>`.
2. Add `row()`: pad with dots so every value ends in the same column.
3. Add `ascii_art()`: greyscale, shrink to 40x25, map brightness to characters.
4. Add `stats()`: GraphQL for repos, stars and commits.
5. Add `lines_changed()`: REST, retrying while GitHub returns 202 (still computing).
6. Add the workflow.

## Troubleshooting
- **401 error:** the token is wrong or expired.
- **Lines of Code looks low:** GitHub was still computing. Run the workflow again.
- **Lines of Code looks huge:** committed dependencies or generated files are counted.
- **Old image still showing:** hard refresh; GitHub caches images.
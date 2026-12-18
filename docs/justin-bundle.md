# Justin's stable DMS bundle

This fork ships from `justinschwerdtfeger/dux-shell:justin-stable`, tracking
published upstream `vX.Y.Z` stable releases with three bar layout features:

- Configurable bar widget inset (`widgetInset`)
- Separate bar inset padding at each end (`barInsetPaddingStart` / `barInsetPaddingEnd`)
- Separate bar widget spacing (`widgetSpacing`) from widget content padding (`widgetPadding`)

Only fork automation lives under `.github/` (`justin-bundle.yml` and
`.github/justin/upstream-stable.json`). Upstream workflows are removed and
excluded from sync merges so upstream release/packaging crons never run here.

## Pipeline behavior

- **Pull requests to `justin-stable`** run the Python automation tests, Go race
  tests, offscreen QML/JS tests inside Nix, and the `linux/amd64` embedded
  bundle build without syncing upstream or publishing releases.
- **Daily at 07:17 UTC**, or a manual **Justin stable bundle** dispatch with
  `sync=true`, reads the upstream releases API and selects the highest numeric
  `vX.Y.Z` release that is neither draft nor prerelease. Unrelated tags and
  prerelease tags are excluded.
- If a newer release exists, `scripts/justin-stable.py` fetches that exact tag,
  merges it with `--no-ff` anchored at the previously recorded release commit
  (so `stable-X.Y` backports do not conflict when advancing to `X.(Y+1)`),
  restores the fork's `.github/` tree (discarding any upstream `.github/`
  additions or workflow conflicts), and updates
  `.github/justin/upstream-stable.json`. Rollbacks, moved tags, divergent patch
  releases on the same minor line, and unrelated histories are rejected.
- If `HEAD` did not change and `justin-<sha>` is already a published release
  with valid `SHA256SUMS`, the workflow verifies it and exits early without
  rebuilding.
- On a new commit (or `sync=false` for an unpublished commit), the workflow
  initializes submodules at their pinned gitlinks, runs all test suites, builds
  `core/bin/dms-linux-amd64` with `distro_binary withshell`, packages the
  bundle, pushes tag `justin-<sha>`, uploads and verifies a draft release,
  fast-forwards `justin-stable`, and publishes the release as latest.

## Bundle contents and conflict handling

Each release `justin-<full-fork-commit>` contains:

- `dms-justin-<full-fork-commit>-linux-amd64.tar.gz` (`/usr/bin/dms`,
  `dms.service`, desktop entries, icon, license)
- `metadata.json` (fork commit, upstream stable tag/commit, submodule commit,
  archive SHA256)
- `SHA256SUMS`

Conflicts outside `.github/`, test failures, or stale branch heads fail the
workflow without creating PRs, issues, or comments anywhere. Resolve upstream
conflicts in a branch targeting `justin-stable`, update
`.github/justin/upstream-stable.json`, and merge the PR in this fork.

Everything runs in CI or during image construction — no runtime updater,
background process, timer, or idle overhead is added to the shell.

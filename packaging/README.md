# Releasing Offbeat

## 1. PyPI (`uvx offbeat` / `uv tool install offbeat`)

1. Create a PyPI Trusted Publisher on [pypi.org](https://pypi.org/manage/account/publishing/) for `kayne-lee/offbeat`, workflow `.github/workflows/release.yml`, environment `pypi`.
2. Tag and push:
   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```
   `.github/workflows/release.yml` verifies the dashboard build, runs tests, builds the wheel/sdist, publishes to PyPI via OIDC, and creates the GitHub Release.

## 2. Homebrew tap (`brew install kayne-lee/tap/offbeat`)

1. Create repository `kayne-lee/homebrew-tap` with `Formula/offbeat.rb` copied from `packaging/homebrew/offbeat.rb`.
2. Update `url`, `sha256` (from the PyPI sdist), and `resource` blocks (generate with `brew update-python-resources offbeat`).

## 3. npm `npx offbeat` launcher

```bash
cd packages/npx-offbeat
npm publish --access public
```

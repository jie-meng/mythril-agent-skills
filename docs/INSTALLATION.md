# Installation & Configuration Guide

## Automatic Setup (Recommended)

Run the interactive dependency checker — it will detect missing tools, install them, and prompt for API keys:

```bash
skills-check gh-operations jira figma imagemagick ffmpeg
```

The checker handles everything described in this document automatically.

---

## Manual Setup Reference

This section documents all dependencies for reference. An AI agent reading this file should use `skills-check` instead of following these steps manually.

### Detect Shell Config File

```bash
echo "$SHELL"
```

| Shell | Config file |
|-------|------------|
| `/bin/zsh` or `/usr/bin/zsh` | `~/.zshrc` |
| `/bin/bash` or `/usr/bin/bash` | `~/.bashrc` (or `~/.bash_profile` on macOS if `~/.bashrc` is not sourced) |
| `/bin/fish` | `~/.config/fish/config.fish` |

On Windows, set credentials as user environment variables (`setx NAME value`, or System Properties → Environment Variables); `skills-check` writes them there.

Credential skill scripts load a variable that is missing from the agent's environment from these files themselves (Windows: user/system environment, then the PowerShell profile), so an agent never needs to `source` them.

---

### GitHub CLI (`gh`)

**Required by**: [gh-operations](../mythril_agent_skills/skills/gh-operations/)

Check:

```bash
gh --version 2>/dev/null && gh auth status 2>/dev/null
```

If `gh` is not installed:

- **macOS**: `brew install gh`
- **Windows**: `winget install --id GitHub.cli`
- **Linux (Ubuntu/Debian)**:
  ```bash
  (type -p wget >/dev/null || (sudo apt update && sudo apt install wget -y)) \
    && sudo mkdir -p -m 755 /etc/apt/keyrings \
    && out=$(mktemp) && wget -nv -O"$out" https://cli.github.com/packages/githubcli-archive-keyring.gpg \
    && cat "$out" | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null \
    && sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && sudo mkdir -p -m 755 /etc/apt/sources.list.d \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
       | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null \
    && sudo apt update \
    && sudo apt install gh -y
  ```

If `gh` is installed but not authenticated:

```bash
gh auth login
```

For GitHub Enterprise:

```bash
gh auth login --hostname <your-ghe-host>
```

**Permissions**: Default scopes from `gh auth login` are sufficient. For project board access: `gh auth refresh -s project`.

---

### Atlassian (`ATLASSIAN_API_TOKEN`, `ATLASSIAN_USER_EMAIL`, `ATLASSIAN_BASE_URL`)

**Required by**: [jira](../mythril_agent_skills/skills/jira/), [confluence](../mythril_agent_skills/skills/confluence/)

No CLI tool needed — uses bundled Python scripts (Python 3.10+ standard library only).

#### `ATLASSIAN_API_TOKEN` (required)

1. Open https://id.atlassian.com/manage-profile/security/api-tokens
2. Click **"Create API token"**
3. Enter a label (e.g. `ai-skills`), click **Create**, then **Copy**

```bash
export ATLASSIAN_API_TOKEN="<token>"
```

#### `ATLASSIAN_USER_EMAIL` (required for Atlassian Cloud)

The email address associated with your Atlassian account:

```bash
export ATLASSIAN_USER_EMAIL="<email>"
```

For Jira Server/DC 8.14+ using Personal Access Tokens, this variable is not needed.

#### `ATLASSIAN_BASE_URL` (optional but recommended)

```bash
export ATLASSIAN_BASE_URL="https://yourcompany.atlassian.net"
```

#### Verify

```bash
python3 <path-to-skills>/jira/scripts/jira_api.py myself
python3 <path-to-skills>/confluence/scripts/confluence_api.py spaces
```

---

### Figma (`FIGMA_ACCESS_TOKEN`)

**Required by**: [figma](../mythril_agent_skills/skills/figma/)

No CLI tool needed — uses a bundled Python script (Python 3.8+ standard library only).

1. Open https://www.figma.com/settings
2. Under **Personal access tokens**, click **"Generate new token"**
3. Grant at least **File content → Read only** access
4. Copy the token (shown only once)

```bash
export FIGMA_ACCESS_TOKEN="<token>"
```

#### Verify

```bash
python3 <path-to-skills>/figma/scripts/figma_fetch.py "https://www.figma.com/design/<file-key>/Name"
```

---

### ImageMagick (`magick`)

**Required by**: [imagemagick](../mythril_agent_skills/skills/imagemagick/)

Check:

```bash
magick -version
```

If `magick` is not installed:

- **macOS**: `brew install imagemagick`
- **Ubuntu/Debian**: `sudo apt-get install imagemagick`
- **Fedora/RHEL**: `sudo dnf install ImageMagick`
- **Windows (winget)**: `winget install --id ImageMagick.ImageMagick`
- **Windows**: Download from https://imagemagick.org/script/download.php

> On older systems with ImageMagick 6.x, use `convert` instead of `magick`.

---

### Word (`python-docx`)

**Required by**: [word](../mythril_agent_skills/skills/word/)

Check:

```bash
python3 -c "import docx; print('python-docx OK')"
```

If not installed:

```bash
pip install mythril-agent-skills[word]
```

Or standalone:

```bash
pip install python-docx
```

---

### Markdown to PDF (`markdown-pdf`)

**Required by**: [md-to-pdf](../mythril_agent_skills/skills/md-to-pdf/)

Check:

```bash
python3 -c "import markdown_pdf; print('markdown-pdf', markdown_pdf.__version__)"
```

If not installed:

```bash
pip install mythril-agent-skills[md-to-pdf]
```

Or standalone:

```bash
pip install markdown-pdf
```

---

### QR code (`segno`, `zxing-cpp`, `pillow`)

**Required by**: [qrcode](../mythril_agent_skills/skills/qrcode/)

`segno` is needed for encoding; `zxing-cpp` + `pillow` for decoding. The `zxing-cpp` wheels bundle the native library, so no system `zbar` install is required.

Check:

```bash
python3 -c "import segno, zxingcpp, PIL; print('qrcode deps OK')"
```

If not installed:

```bash
pip install mythril-agent-skills[qrcode]
```

Or standalone:

```bash
pip install segno zxing-cpp pillow
```

---

### FFmpeg (`ffmpeg`, `ffprobe`)

**Required by**: [ffmpeg](../mythril_agent_skills/skills/ffmpeg/)

Check:

```bash
ffmpeg -version
ffprobe -version
```

If `ffmpeg` is not installed:

- **macOS**: `brew install ffmpeg`
- **Ubuntu/Debian**: `sudo apt-get install ffmpeg`
- **Fedora/RHEL**: `sudo dnf install ffmpeg-free` (or enable RPM Fusion for full `ffmpeg`)
- **Windows (scoop)**: `scoop install ffmpeg`
- **Windows (choco)**: `choco install ffmpeg`
- **Windows (winget)**: `winget install --id Gyan.FFmpeg`

`ffprobe` is bundled with FFmpeg and should be available automatically after installing `ffmpeg`.

---

### Reload Shell Config

After setting variables, reload:

```bash
source ~/.zshrc   # or ~/.bashrc, depending on your shell
```

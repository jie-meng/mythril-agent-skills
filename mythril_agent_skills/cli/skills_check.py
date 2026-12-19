#!/usr/bin/env python3
"""Skills Check - Interactive dependency checker and configurator.

Checks CLI tools and environment variables required by installed skills.
Automatically installs missing CLI tools (with user confirmation), prompts
for missing API keys/tokens, and saves them to the user's shell config file.

Usage:
    skills-check                    # Interactive: select skills to check
    skills-check gh-operations jira # Check specific skills
"""

from __future__ import annotations

import getpass
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = platform.system() == "Windows"
IS_MACOS = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"


# --- Platform bootstrap ---


def _enable_windows_ansi() -> None:
    """Enable ANSI escape sequences on Windows 10+ terminals."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        kernel32.SetConsoleMode(handle, mode.value | 4)
    except Exception:
        pass


def _ensure_curses() -> None:
    """Import curses, auto-installing windows-curses on Windows if needed."""
    try:
        import curses as _  # noqa: F401
    except ImportError:
        if IS_WINDOWS:
            print("Installing windows-curses ...")
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "windows-curses"],
                stdout=subprocess.DEVNULL,
            )
        else:
            print(
                "Error: curses module not available. "
                "Please install Python with curses support."
            )
            sys.exit(1)


_enable_windows_ansi()
_ensure_curses()

import curses  # noqa: E402 — must import after _ensure_curses()

GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
RED = "\033[0;31m"
BOLD = "\033[1m"
DIM = "\033[2m"
NC = "\033[0m"

SKILL_GH_OPERATIONS = "gh-operations"
SKILL_CODE_REVIEW_STAGED = "code-review-staged"
SKILL_BRANCH_DIFF_REVIEW = "branch-diff-review"
SKILL_REPO_BASELINE = "repo-baseline"
SKILL_CODE_REVIEW_PR = "github-code-review-pr"
SKILL_PR_CREATE = "github-pr-create"
SKILL_JIRA = "jira"
SKILL_CONFLUENCE = "confluence"
SKILL_NOTION = "notion"
SKILL_JENKINS = "jenkins"
SKILL_FIGMA = "figma"
SKILL_IMAGEMAGICK = "imagemagick"
SKILL_FFMPEG = "ffmpeg"
SKILL_GIT_REPO_READER = "git-repo-reader"
SKILL_GLEAN = "glean"
SKILL_TRELLO = "trello"
SKILL_EXCEL = "excel"
SKILL_PDF = "pdf"
SKILL_WORD = "word"
SKILL_MD_TO_PDF = "md-to-pdf"
SKILL_QRCODE = "qrcode"
SKILL_STORY_POINT_ESTIMATE = "story-point-estimate"
SKILL_BROWSER_OPERATOR = "browser-operator"
SKILL_ANDROID_SCREEN_READER = "android-screen-reader"
SKILL_IOS_SCREEN_READER = "ios-screen-reader"
SKILL_MOBILE_OPERATOR = "mobile-operator"

CHECKABLE_SKILLS = [
    SKILL_GIT_REPO_READER,
    SKILL_CODE_REVIEW_STAGED,
    SKILL_BRANCH_DIFF_REVIEW,
    SKILL_REPO_BASELINE,
    SKILL_GH_OPERATIONS,
    SKILL_CODE_REVIEW_PR,
    SKILL_PR_CREATE,
    SKILL_JIRA,
    SKILL_CONFLUENCE,
    SKILL_NOTION,
    SKILL_JENKINS,
    SKILL_FIGMA,
    SKILL_GLEAN,
    SKILL_TRELLO,
    SKILL_EXCEL,
    SKILL_PDF,
    SKILL_WORD,
    SKILL_MD_TO_PDF,
    SKILL_QRCODE,
    SKILL_STORY_POINT_ESTIMATE,
    SKILL_IMAGEMAGICK,
    SKILL_FFMPEG,
    SKILL_BROWSER_OPERATOR,
    SKILL_ANDROID_SCREEN_READER,
    SKILL_IOS_SCREEN_READER,
    SKILL_MOBILE_OPERATOR,
]


WINDOWS_USER_ENV = Path("HKCU") / "Environment"


def _detect_shell_config() -> Path:
    """Detect where the user's environment variables are kept.

    On Windows that is the user environment in the registry (what ``setx``
    and the Environment Variables dialog write), which every new process —
    PowerShell, cmd, Git Bash, IDEs, agents — inherits. An ``export`` line
    in a PowerShell profile would be a syntax error there.
    """
    if IS_WINDOWS:
        return WINDOWS_USER_ENV
    shell = os.environ.get("SHELL", "")
    home = Path.home()
    if "zsh" in shell:
        return home / ".zshrc"
    elif "fish" in shell:
        return home / ".config" / "fish" / "config.fish"
    elif "bash" in shell:
        bashrc = home / ".bashrc"
        bash_profile = home / ".bash_profile"
        if IS_MACOS and bash_profile.exists() and not bashrc.exists():
            return bash_profile
        return bashrc

    zshrc = home / ".zshrc"
    if zshrc.exists():
        return zshrc
    return home / ".bashrc"


def _read_config_file(config_path: Path) -> str:
    """Read config file contents, return empty string if not exists."""
    if config_path.exists():
        return config_path.read_text()
    return ""


def _env_var_exists_in_config(config_path: Path, var_name: str) -> bool:
    """Check if an env var export already exists in the config file."""
    content = _read_config_file(config_path)
    pattern = rf"^export\s+{re.escape(var_name)}="
    return bool(re.search(pattern, content, re.MULTILINE))


def _broadcast_windows_env_change() -> None:
    """Tell running Windows apps (Explorer, terminals) the environment changed."""
    import ctypes

    hwnd_broadcast, wm_settingchange, smto_abortifhung = 0xFFFF, 0x001A, 0x0002
    result = ctypes.c_ulong()
    ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
        hwnd_broadcast,
        wm_settingchange,
        0,
        "Environment",
        smto_abortifhung,
        5000,
        ctypes.byref(result),
    )


def _set_windows_user_env(var_name: str, value: str) -> None:
    """Store a variable in the Windows user environment (HKCU\\Environment)."""
    import winreg  # type: ignore[import-not-found]

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, var_name, 0, winreg.REG_SZ, value)
    try:
        _broadcast_windows_env_change()
    except (AttributeError, OSError):
        pass
    print(f"    {GREEN}Saved{NC} {var_name} to your Windows user environment")
    os.environ[var_name] = value


def _append_env_var(config_path: Path, var_name: str, value: str) -> None:
    """Append an export statement to the shell config file.

    On Windows the variable goes to the user environment instead.
    """
    if config_path == WINDOWS_USER_ENV:
        _set_windows_user_env(var_name, value)
        return
    content = _read_config_file(config_path)

    if _env_var_exists_in_config(config_path, var_name):
        lines = content.splitlines()
        new_lines = []
        pattern = rf"^export\s+{re.escape(var_name)}="
        for line in lines:
            if re.match(pattern, line):
                new_lines.append(f'export {var_name}="{value}"')
            else:
                new_lines.append(line)
        config_path.write_text("\n".join(new_lines) + "\n")
        print(f"    {GREEN}Updated{NC} {var_name} in {config_path}")
    else:
        with open(config_path, "a") as f:
            if content and not content.endswith("\n"):
                f.write("\n")
            f.write(f'export {var_name}="{value}"\n')
        print(f"    {GREEN}Added{NC} {var_name} to {config_path}")

    os.environ[var_name] = value


def _prompt_value(prompt_text: str, secret: bool = False) -> str | None:
    """Prompt user for a value. Returns None if user skips."""
    try:
        if secret:
            value = getpass.getpass(f"    {prompt_text}: ")
        else:
            value = input(f"    {prompt_text}: ")
        return value.strip() if value.strip() else None
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def _confirm(prompt_text: str, default: bool = True) -> bool:
    """Ask user a yes/no question."""
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"    {prompt_text} {suffix} ").strip().lower()
        if not answer:
            return default
        return answer in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def _run_command(
    cmd: list[str], check: bool = False, **kwargs: object
) -> subprocess.CompletedProcess[str]:
    """Run a command and return result."""
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=check,
        **kwargs,  # type: ignore[arg-type]
    )


# --- Platform install hints ---

_GH_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["brew install gh"],
    "Linux (Debian/Ubuntu)": ["sudo apt-get install gh"],
    "Linux (Fedora/RHEL)": ["sudo dnf install gh"],
    "Windows (scoop)": ["scoop install gh"],
    "Windows (choco)": ["choco install gh"],
    "Windows (winget)": ["winget install --id GitHub.cli"],
}

_IMAGEMAGICK_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["brew install imagemagick"],
    "Linux (Debian/Ubuntu)": ["sudo apt-get install imagemagick"],
    "Linux (Fedora/RHEL)": ["sudo dnf install ImageMagick"],
    "Windows (scoop)": ["scoop install imagemagick"],
    "Windows (choco)": ["choco install imagemagick"],
    "Windows (winget)": ["winget install --id ImageMagick.ImageMagick"],
}

_FFMPEG_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["brew install ffmpeg"],
    "Linux (Debian/Ubuntu)": ["sudo apt-get install ffmpeg"],
    "Linux (Fedora/RHEL)": ["sudo dnf install ffmpeg-free"],
    "Windows (scoop)": ["scoop install ffmpeg"],
    "Windows (choco)": ["choco install ffmpeg"],
    "Windows (winget)": ["winget install --id Gyan.FFmpeg"],
}


_ADB_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["brew install android-platform-tools"],
    "Linux (Debian/Ubuntu)": ["sudo apt-get install adb"],
    "Linux (Fedora/RHEL)": ["sudo dnf install android-tools"],
    "Windows (scoop)": ["scoop install adb"],
    "Windows (choco)": ["choco install adb"],
    "Windows (winget)": ["winget install --id Google.PlatformTools"],
}


def _print_install_hints(hints: dict[str, list[str]], url: str) -> None:
    """Print platform-specific install commands."""
    print(f"    {BOLD}Install options:{NC}")
    for platform_name, cmds in hints.items():
        for cmd in cmds:
            print(f"      {DIM}{platform_name}:{NC} {cmd}")
    print(f"      {DIM}More info:{NC} {url}")


# --- GitHub CLI ---


def _install_gh() -> bool:
    """Attempt to install GitHub CLI based on platform."""
    if IS_MACOS:
        if shutil.which("brew"):
            print(f"    {YELLOW}Installing gh via Homebrew...{NC}")
            result = subprocess.run(["brew", "install", "gh"], capture_output=False)
            return result.returncode == 0
        else:
            print(f"    {RED}Homebrew not found.{NC} Install gh manually:")
            _print_install_hints(_GH_INSTALL_HINTS, "https://cli.github.com/")
            return False
    elif IS_LINUX:
        if shutil.which("apt-get"):
            print(f"    {YELLOW}Installing gh via apt...{NC}")
            cmds = [
                "type -p wget >/dev/null || (sudo apt update && sudo apt install wget -y)",
                "sudo mkdir -p -m 755 /etc/apt/keyrings",
                'out=$(mktemp) && wget -nv -O"$out" https://cli.github.com/packages/githubcli-archive-keyring.gpg'
                ' && cat "$out" | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null'
                " && sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg",
                "sudo mkdir -p -m 755 /etc/apt/sources.list.d",
                'echo "deb [arch=$(dpkg --print-architecture)'
                " signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg]"
                ' https://cli.github.com/packages stable main"'
                " | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null",
                "sudo apt update && sudo apt install gh -y",
            ]
            for cmd in cmds:
                result = subprocess.run(cmd, shell=True)
                if result.returncode != 0:
                    print(f"    {RED}Installation step failed.{NC}")
                    return False
            return True
        elif shutil.which("dnf"):
            print(f"    {YELLOW}Installing gh via dnf...{NC}")
            result = subprocess.run(
                ["sudo", "dnf", "install", "-y", "gh"], capture_output=False
            )
            return result.returncode == 0
        else:
            print(f"    {RED}No supported package manager found.{NC}")
            _print_install_hints(_GH_INSTALL_HINTS, "https://cli.github.com/")
            return False
    elif IS_WINDOWS:
        if shutil.which("scoop"):
            print(f"    {YELLOW}Installing gh via scoop...{NC}")
            result = subprocess.run(["scoop", "install", "gh"], capture_output=False)
            return result.returncode == 0
        elif shutil.which("choco"):
            print(f"    {YELLOW}Installing gh via Chocolatey...{NC}")
            result = subprocess.run(
                ["choco", "install", "gh", "-y"], capture_output=False
            )
            return result.returncode == 0
        elif shutil.which("winget"):
            print(f"    {YELLOW}Installing gh via winget...{NC}")
            result = subprocess.run(
                ["winget", "install", "--id", "GitHub.cli"],
                capture_output=False,
            )
            return result.returncode == 0
        else:
            print(f"    {RED}No package manager found (scoop/choco/winget).{NC}")
            _print_install_hints(_GH_INSTALL_HINTS, "https://cli.github.com/")
            return False
    return False


def check_gh_operations(config_path: Path) -> bool:
    """Check and configure GitHub CLI."""
    print(f"\n{BOLD}GitHub CLI (gh):{NC}")

    if not shutil.which("gh"):
        print(f"  Status:   {RED}NOT INSTALLED{NC}")
        if _confirm("Install gh now?"):
            if not _install_gh():
                return False
            if not shutil.which("gh"):
                print(f"    {RED}gh still not found after install.{NC}")
                return False
            print(f"    {GREEN}gh installed successfully.{NC}")
        else:
            print(f"    {DIM}Skipped.{NC} Install manually:")
            _print_install_hints(_GH_INSTALL_HINTS, "https://cli.github.com/")
            return False

    gh_auth = _run_command(["gh", "auth", "status"])
    if gh_auth.returncode != 0:
        print(f"  Status:   {YELLOW}installed, NOT AUTHENTICATED{NC}")
        if _confirm("Run 'gh auth login' now?"):
            subprocess.run(["gh", "auth", "login"])
            gh_auth = _run_command(["gh", "auth", "status"])
            if gh_auth.returncode != 0:
                print(f"    {RED}Authentication failed or cancelled.{NC}")
                return False
        else:
            print(f"    {DIM}Skipped. Run 'gh auth login' manually.{NC}")
            return False

    print(f"  Status:   {GREEN}installed, authenticated{NC}")
    return True


# --- Jira ---


def check_atlassian(config_path: Path, skills: list[str]) -> bool:
    """Check and configure Atlassian credentials (shared by Jira and Confluence)."""
    print(f"\n{BOLD}Atlassian (Jira / Confluence):{NC}")

    all_ok = True

    token = os.environ.get("ATLASSIAN_API_TOKEN")
    if token:
        masked = f"...{token[-4:]}" if len(token) >= 4 else "set"
        print(f"  ATLASSIAN_API_TOKEN:   {GREEN}set{NC} (ending in {masked})")
    else:
        print(f"  ATLASSIAN_API_TOKEN:   {RED}NOT SET{NC}")
        print("    How to get it:")
        print(
            f"    1. Open {BOLD}https://id.atlassian.com/manage-profile/security/api-tokens{NC}"
        )
        print('    2. Click "Create API token", copy the token')
        value = _prompt_value(
            "Paste your Atlassian API token (or Enter to skip)", secret=True
        )
        if value:
            _append_env_var(config_path, "ATLASSIAN_API_TOKEN", value)
        else:
            all_ok = False

    email = os.environ.get("ATLASSIAN_USER_EMAIL")
    if email:
        at_idx = email.find("@")
        if at_idx > 1:
            masked_email = email[0] + "***" + email[at_idx:]
        else:
            masked_email = "***"
        print(f"  ATLASSIAN_USER_EMAIL:  {GREEN}set{NC} ({masked_email})")
    else:
        print(f"  ATLASSIAN_USER_EMAIL:  {RED}NOT SET{NC} (Required for Jira Cloud)")
        value = _prompt_value("Enter your Atlassian account email (or Enter to skip)")
        if value:
            _append_env_var(config_path, "ATLASSIAN_USER_EMAIL", value)
        else:
            all_ok = False

    url = os.environ.get("ATLASSIAN_BASE_URL")
    if url:
        print(f"  ATLASSIAN_BASE_URL:    {GREEN}{url}{NC}")
    else:
        print(f"  ATLASSIAN_BASE_URL:    {YELLOW}NOT SET{NC} (Optional, recommended)")
        print("    Example: https://yourcompany.atlassian.net")
        value = _prompt_value("Enter your Atlassian base URL (or Enter to skip)")
        if value:
            _append_env_var(config_path, "ATLASSIAN_BASE_URL", value)
            url = value

    if SKILL_JIRA in skills:
        jira_url = os.environ.get("JIRA_BASE_URL")
        if jira_url:
            print(f"  JIRA_BASE_URL:         {GREEN}{jira_url}{NC}")
        elif url:
            print(f"  JIRA_BASE_URL:         {DIM}(inherits ATLASSIAN_BASE_URL){NC}")
        else:
            print(f"  JIRA_BASE_URL:         {DIM}not set{NC} (Optional — override for Jira)")
            print("    Set this if your Jira instance uses a different URL than Confluence.")
            print("    Press Enter to inherit ATLASSIAN_BASE_URL.")
            value = _prompt_value("Enter your Jira base URL (or Enter to skip)")
            if value:
                _append_env_var(config_path, "JIRA_BASE_URL", value)

    if SKILL_CONFLUENCE in skills:
        conf_url = os.environ.get("CONFLUENCE_BASE_URL")
        if conf_url:
            print(f"  CONFLUENCE_BASE_URL:   {GREEN}{conf_url}{NC}")
        elif url:
            print(f"  CONFLUENCE_BASE_URL:   {DIM}(inherits ATLASSIAN_BASE_URL){NC}")
        else:
            print(f"  CONFLUENCE_BASE_URL:   {DIM}not set{NC} (Optional — override for Confluence)")
            print("    Set this if your Confluence instance uses a different URL than Jira.")
            print("    Press Enter to inherit ATLASSIAN_BASE_URL.")
            value = _prompt_value("Enter your Confluence base URL (or Enter to skip)")
            if value:
                _append_env_var(config_path, "CONFLUENCE_BASE_URL", value)

    return all_ok


# --- Notion ---


def check_notion(config_path: Path) -> bool:
    """Check and configure the Notion personal access token (PAT)."""
    print(f"\n{BOLD}Notion:{NC}")

    token = os.environ.get("NOTION_API_KEY")
    if token:
        masked = f"...{token[-4:]}" if len(token) >= 4 else "set"
        print(f"  NOTION_API_KEY:  {GREEN}set{NC} (ending in {masked})")
        return True

    print(f"  NOTION_API_KEY:  {RED}NOT SET{NC}")
    print("    How to get it:")
    print(f"    1. Open {BOLD}https://www.notion.so/developers/tokens{NC}")
    print('    2. Select "New token", choose the "Notion API" capability, set an expiration')
    print('    3. Select "Create token" and copy it — it is shown only once')
    print("    4. Business/Enterprise: ask a workspace owner to allow PATs in Settings -> Connections")
    value = _prompt_value("Paste your Notion API key (or Enter to skip)", secret=True)
    if value:
        _append_env_var(config_path, "NOTION_API_KEY", value)
        return True
    return False


# --- Trello ---


def check_trello(config_path: Path) -> bool:
    """Check and configure both Trello credentials."""
    print(f"\n{BOLD}Trello:{NC}")

    all_ok = True
    specs = (
        ("TRELLO_API_KEY", "Trello API key"),
        ("TRELLO_API_TOKEN", "Trello API token"),
    )
    for var, label in specs:
        value = os.environ.get(var)
        if value:
            masked = f"...{value[-4:]}" if len(value) >= 4 else "set"
            print(f"  {var}: {GREEN}set{NC} (ending in {masked})")
        else:
            print(f"  {var}: {RED}NOT SET{NC}")
            if var == "TRELLO_API_KEY":
                print("    How to get both:")
                print(f"    1. Open {BOLD}https://trello.com/app-key{NC}")
                print('    2. If no key is shown, create an app at https://trello.com/apps/admin')
                print('       (choose "My app doesn\'t use Power-up capabilities";')
                print('       set a callback URL like http://localhost:8766/callback;')
                print('       client security type: Public)')
                print('    3. Generate a new API Key in the API Key section')
                print('    4. Click the "Token" link in the right-hand text, allow access,')
                print('       and copy the user token (the "Secret" field is NOT the token)')
            entered = _prompt_value(
                f"Paste your {label} (or Enter to skip)", secret=True
            )
            if entered:
                _append_env_var(config_path, var, entered)
            else:
                all_ok = False
    return all_ok


# --- Jenkins ---


def check_jenkins(config_path: Path) -> bool:
    """Check and configure Jenkins URL, username, and API token."""
    print(f"\n{BOLD}Jenkins:{NC}")

    all_ok = True

    url = os.environ.get("JENKINS_URL")
    if url:
        print(f"  JENKINS_URL:       {GREEN}{url}{NC}")
    else:
        print(f"  JENKINS_URL:       {RED}NOT SET{NC}")
        print("    Example: https://ci.example.com:8443 (a context path is allowed)")
        value = _prompt_value("Enter your Jenkins base URL (or Enter to skip)")
        if value:
            _append_env_var(config_path, "JENKINS_URL", value)
            url = value
        else:
            all_ok = False

    user = os.environ.get("JENKINS_USER")
    if user:
        print(f"  JENKINS_USER:      {GREEN}set{NC} ({user})")
    else:
        print(f"  JENKINS_USER:      {RED}NOT SET{NC}")
        value = _prompt_value("Enter your Jenkins username (or Enter to skip)")
        if value:
            _append_env_var(config_path, "JENKINS_USER", value)
        else:
            all_ok = False

    token = os.environ.get("JENKINS_API_TOKEN")
    if token:
        masked = f"...{token[-4:]}" if len(token) >= 4 else "set"
        print(f"  JENKINS_API_TOKEN: {GREEN}set{NC} (ending in {masked})")
    else:
        print(f"  JENKINS_API_TOKEN: {RED}NOT SET{NC}")
        print("    How to get it:")
        print(
            f"    1. Open your Jenkins ({BOLD}{url or 'JENKINS_URL'}{NC}),"
            " click your username (top right) -> Security"
        )
        print('    2. Under "API Token" click "Add new Token" -> Generate')
        print("    3. Copy the token — it is shown only once")
        print("    Official docs: https://www.jenkins.io/doc/book/managing/security/#api-tokens")
        value = _prompt_value("Paste your Jenkins API token (or Enter to skip)", secret=True)
        if value:
            _append_env_var(config_path, "JENKINS_API_TOKEN", value)
        else:
            all_ok = False

    return all_ok


# --- Figma ---


def check_figma(config_path: Path) -> bool:
    """Check and configure Figma access token."""
    print(f"\n{BOLD}Figma:{NC}")

    token = os.environ.get("FIGMA_ACCESS_TOKEN")
    if token:
        masked = f"...{token[-4:]}" if len(token) >= 4 else "set"
        print(f"  FIGMA_ACCESS_TOKEN:  {GREEN}set{NC} (ending in {masked})")
        return True

    print(f"  FIGMA_ACCESS_TOKEN:  {RED}NOT SET{NC}")
    print("    How to get it:")
    print(f"    1. Open {BOLD}https://www.figma.com/settings{NC}")
    print('    2. Under "Personal access tokens", generate a new token')
    print("    3. Grant at least: File content -> Read only")
    value = _prompt_value(
        "Paste your Figma access token (or Enter to skip)", secret=True
    )
    if value:
        _append_env_var(config_path, "FIGMA_ACCESS_TOKEN", value)
        return True
    return False


# --- Glean ---


_GLEAN_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["brew install gleanwork/tap/glean-cli"],
    "Manual": [
        "curl -fsSL https://raw.githubusercontent.com/gleanwork/glean-cli/main/install.sh | sh"
    ],
}


def _install_glean() -> bool:
    """Attempt to install Glean CLI based on platform."""
    if IS_MACOS:
        if shutil.which("brew"):
            print(f"    {YELLOW}Installing glean via Homebrew...{NC}")
            result = subprocess.run(
                ["brew", "install", "gleanwork/tap/glean-cli"], capture_output=False
            )
            return result.returncode == 0
        else:
            print(f"    {RED}Homebrew not found.{NC} Install glean manually:")
            _print_install_hints(
                _GLEAN_INSTALL_HINTS,
                "https://github.com/gleanwork/glean-cli",
            )
            return False
    else:
        print(f"    {YELLOW}Installing glean via install script...{NC}")
        result = subprocess.run(
            ["sh", "-c", "curl -fsSL https://raw.githubusercontent.com/gleanwork/glean-cli/main/install.sh | sh"],
            capture_output=False,
        )
        return result.returncode == 0


def _glean_is_authenticated() -> bool:
    """Check whether glean CLI is configured and authenticated."""
    result = _run_command(["glean", "auth", "status"])
    output = (result.stdout + result.stderr).lower()
    if result.returncode != 0 or "not configured" in output:
        return False
    return True


def check_glean(config_path: Path) -> bool:
    """Check and configure Glean CLI."""
    print(f"\n{BOLD}Glean CLI (glean):{NC}")

    if not shutil.which("glean"):
        print(f"  Status:   {RED}NOT INSTALLED{NC}")
        if _confirm("Install glean now?"):
            if not _install_glean():
                return False
            if not shutil.which("glean"):
                print(f"    {RED}glean still not found after install.{NC}")
                return False
            print(f"    {GREEN}glean installed successfully.{NC}")
        else:
            print(f"    {DIM}Skipped.{NC} Install manually:")
            _print_install_hints(
                _GLEAN_INSTALL_HINTS,
                "https://github.com/gleanwork/glean-cli",
            )
            return False

    if _glean_is_authenticated():
        print(f"  Status:   {GREEN}installed, authenticated{NC}")
        return True

    token = os.environ.get("GLEAN_API_TOKEN")
    host = os.environ.get("GLEAN_HOST")
    if token and host:
        masked = f"...{token[-4:]}" if len(token) >= 4 else "set"
        print(f"  Status:   {GREEN}env-var auth configured{NC}")
        print(f"  GLEAN_API_TOKEN:  {GREEN}set{NC} (ending in {masked})")
        print(f"  GLEAN_HOST:       {GREEN}{host}{NC}")
        return True

    print(f"  Status:   {YELLOW}installed, NOT AUTHENTICATED{NC}")
    if _confirm("Run 'glean auth login' now?"):
        subprocess.run(["glean", "auth", "login"])
        if not _glean_is_authenticated():
            print(f"    {RED}Authentication failed or cancelled.{NC}")
            print("    Alternative: set GLEAN_API_TOKEN and GLEAN_HOST env vars")
            return False
    else:
        print(f"    {DIM}Skipped.{NC}")
        print("    Run 'glean auth login' or set GLEAN_API_TOKEN + GLEAN_HOST")
        return False

    print(f"  Status:   {GREEN}installed, authenticated{NC}")
    return True


# --- Python package helpers ---


def _check_python_package(name: str) -> str | None:
    """Return version string of a Python package if installed, else None."""
    try:
        result = _run_command(
            [sys.executable, "-c", f"import {name}; print({name}.__version__)"]
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    return None


def _install_pip_package(name: str) -> bool:
    """Install a Python package via pip."""
    print(f"    {YELLOW}Installing {name} via pip...{NC}")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", name],
        capture_output=False,
    )
    return result.returncode == 0


# --- Excel (openpyxl) ---


def check_excel(config_path: Path, label: str = "Excel") -> bool:
    """Check that openpyxl is installed (excel, story-point-estimate)."""
    print(f"\n{BOLD}{label} (openpyxl):{NC}")

    version = _check_python_package("openpyxl")
    if version:
        print(f"  openpyxl: {GREEN}installed{NC} ({DIM}{version}{NC})")
        return True

    print(f"  openpyxl: {RED}NOT INSTALLED{NC}")
    if _confirm("Install openpyxl now?"):
        if not _install_pip_package("openpyxl"):
            print(f"    {RED}Installation failed.{NC}")
            print(f"    {BOLD}Install manually:{NC} pip install openpyxl")
            return False
        version = _check_python_package("openpyxl")
        if not version:
            print(f"    {RED}openpyxl still not importable after install.{NC}")
            return False
        print(f"    {GREEN}openpyxl {version} installed successfully.{NC}")
        return True
    else:
        print(f"    {DIM}Skipped.{NC} Install manually: pip install openpyxl")
        return False


# --- PDF (pypdf + pdfplumber) ---


def check_pdf(config_path: Path) -> bool:
    """Check that pypdf and pdfplumber are installed for the PDF skill."""
    print(f"\n{BOLD}PDF (pypdf + pdfplumber):{NC}")
    all_ok = True

    for pkg in ("pypdf", "pdfplumber"):
        version = _check_python_package(pkg)
        if version:
            print(f"  {pkg}: {GREEN}installed{NC} ({DIM}{version}{NC})")
        else:
            print(f"  {pkg}: {RED}NOT INSTALLED{NC}")
            if _confirm(f"Install {pkg} now?"):
                if not _install_pip_package(pkg):
                    print(f"    {RED}Installation failed.{NC}")
                    print(f"    {BOLD}Install manually:{NC} pip install {pkg}")
                    all_ok = False
                    continue
                version = _check_python_package(pkg)
                if not version:
                    print(
                        f"    {RED}{pkg} still not importable after install.{NC}"
                    )
                    all_ok = False
                    continue
                print(f"    {GREEN}{pkg} {version} installed successfully.{NC}")
            else:
                print(f"    {DIM}Skipped.{NC} Install manually: pip install {pkg}")
                all_ok = False

    version = _check_python_package("pypdfium2")
    if version:
        print(f"  pypdfium2: {GREEN}installed{NC} ({DIM}{version}{NC})")
    else:
        print(
            f"  pypdfium2: {YELLOW}not installed{NC} "
            f"({DIM}optional — needed for to-images{NC})"
        )

    return all_ok


# --- Markdown to PDF (markdown-pdf) ---


def _check_markdown_pdf_version() -> str | None:
    """Return markdown-pdf version if installed, else None.

    markdown_pdf has no __version__ attribute, so we fall back to
    importlib.metadata.
    """
    try:
        result = _run_command(
            [
                sys.executable,
                "-c",
                "from importlib.metadata import version; print(version('markdown-pdf'))",
            ]
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    return None


def check_md_to_pdf(config_path: Path) -> bool:
    """Check that markdown-pdf is installed for the md-to-pdf skill."""
    print(f"\n{BOLD}Markdown to PDF (markdown-pdf):{NC}")

    version = _check_markdown_pdf_version()
    if version:
        print(f"  markdown-pdf: {GREEN}installed{NC} ({DIM}{version}{NC})")
        return True

    print(f"  markdown-pdf: {RED}NOT INSTALLED{NC}")
    if _confirm("Install markdown-pdf now?"):
        if not _install_pip_package("markdown-pdf"):
            print(f"    {RED}Installation failed.{NC}")
            print(f"    {BOLD}Install manually:{NC} pip install markdown-pdf")
            return False
        version = _check_markdown_pdf_version()
        if not version:
            print(f"    {RED}markdown-pdf still not importable after install.{NC}")
            return False
        print(f"    {GREEN}markdown-pdf {version} installed successfully.{NC}")
        return True
    else:
        print(f"    {DIM}Skipped.{NC} Install manually: pip install markdown-pdf")
        return False


# --- QR code (segno + zxing-cpp + Pillow) ---

# (pip distribution name, import name)
_QRCODE_PACKAGES = (("segno", "segno"), ("zxing-cpp", "zxingcpp"), ("pillow", "PIL"))


def _check_dist_version(dist: str, module: str) -> str | None:
    """Return installed version of a distribution if its module imports."""
    try:
        result = _run_command(
            [
                sys.executable,
                "-c",
                f"import {module}; from importlib.metadata import version; "
                f"print(version('{dist}'))",
            ]
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    return None


def check_qrcode(config_path: Path) -> bool:
    """Check that segno, zxing-cpp and Pillow are installed for the qrcode skill."""
    print(f"\n{BOLD}QR code (segno + zxing-cpp + pillow):{NC}")
    all_ok = True

    for dist, module in _QRCODE_PACKAGES:
        version = _check_dist_version(dist, module)
        if version:
            print(f"  {dist}: {GREEN}installed{NC} ({DIM}{version}{NC})")
            continue
        print(f"  {dist}: {RED}NOT INSTALLED{NC}")
        if not _confirm(f"Install {dist} now?"):
            print(f"    {DIM}Skipped.{NC} Install manually: pip install {dist}")
            all_ok = False
            continue
        if not _install_pip_package(dist):
            print(f"    {RED}Installation failed.{NC}")
            print(f"    {BOLD}Install manually:{NC} pip install {dist}")
            all_ok = False
            continue
        version = _check_dist_version(dist, module)
        if not version:
            print(f"    {RED}{dist} still not importable after install.{NC}")
            all_ok = False
            continue
        print(f"    {GREEN}{dist} {version} installed successfully.{NC}")

    return all_ok


# --- Word (python-docx) ---


def check_word(config_path: Path) -> bool:
    """Check that python-docx is installed for the Word skill."""
    print(f"\n{BOLD}Word (python-docx):{NC}")

    version = _check_dist_version("python-docx", "docx")
    if version:
        print(f"  python-docx: {GREEN}installed{NC} ({DIM}{version}{NC})")
        return True

    print(f"  python-docx: {RED}NOT INSTALLED{NC}")
    if not _confirm("Install python-docx now?"):
        print(f"    {DIM}Skipped.{NC} Install manually: pip install python-docx")
        return False
    if not _install_pip_package("python-docx"):
        print(f"    {RED}Installation failed.{NC}")
        print(f"    {BOLD}Install manually:{NC} pip install python-docx")
        return False
    version = _check_dist_version("python-docx", "docx")
    if not version:
        print(f"    {RED}python-docx still not importable after install.{NC}")
        return False
    print(f"    {GREEN}python-docx {version} installed successfully.{NC}")
    return True


# --- ImageMagick ---


def _install_imagemagick() -> bool:
    """Attempt to install ImageMagick based on platform."""
    if IS_MACOS:
        if shutil.which("brew"):
            print(f"    {YELLOW}Installing ImageMagick via Homebrew...{NC}")
            result = subprocess.run(
                ["brew", "install", "imagemagick"], capture_output=False
            )
            return result.returncode == 0
        else:
            print(f"    {RED}Homebrew not found.{NC} Install ImageMagick manually:")
            _print_install_hints(
                _IMAGEMAGICK_INSTALL_HINTS,
                "https://imagemagick.org/script/download.php",
            )
            return False
    elif IS_LINUX:
        if shutil.which("apt-get"):
            print(f"    {YELLOW}Installing ImageMagick via apt...{NC}")
            result = subprocess.run(
                ["sudo", "apt-get", "install", "-y", "imagemagick"],
                capture_output=False,
            )
            return result.returncode == 0
        elif shutil.which("dnf"):
            print(f"    {YELLOW}Installing ImageMagick via dnf...{NC}")
            result = subprocess.run(
                ["sudo", "dnf", "install", "-y", "ImageMagick"],
                capture_output=False,
            )
            return result.returncode == 0
        else:
            print(f"    {RED}No supported package manager found.{NC}")
            _print_install_hints(
                _IMAGEMAGICK_INSTALL_HINTS,
                "https://imagemagick.org/script/download.php",
            )
            return False
    elif IS_WINDOWS:
        if shutil.which("scoop"):
            print(f"    {YELLOW}Installing ImageMagick via scoop...{NC}")
            result = subprocess.run(
                ["scoop", "install", "imagemagick"], capture_output=False
            )
            return result.returncode == 0
        elif shutil.which("choco"):
            print(f"    {YELLOW}Installing ImageMagick via Chocolatey...{NC}")
            result = subprocess.run(
                ["choco", "install", "imagemagick", "-y"], capture_output=False
            )
            return result.returncode == 0
        elif shutil.which("winget"):
            print(f"    {YELLOW}Installing ImageMagick via winget...{NC}")
            result = subprocess.run(
                ["winget", "install", "--id", "ImageMagick.ImageMagick"],
                capture_output=False,
            )
            return result.returncode == 0
        else:
            print(f"    {RED}No package manager found (scoop/choco/winget).{NC}")
            _print_install_hints(
                _IMAGEMAGICK_INSTALL_HINTS,
                "https://imagemagick.org/script/download.php",
            )
            return False
    return False


def check_imagemagick(config_path: Path) -> bool:
    """Check and configure ImageMagick CLI."""
    print(f"\n{BOLD}ImageMagick (magick):{NC}")

    if not shutil.which("magick"):
        print(f"  Status:   {RED}NOT INSTALLED{NC}")
        if _confirm("Install ImageMagick now?"):
            if not _install_imagemagick():
                return False
            if not shutil.which("magick"):
                print(f"    {RED}magick still not found after install.{NC}")
                return False
            print(f"    {GREEN}ImageMagick installed successfully.{NC}")
        else:
            print(f"    {DIM}Skipped.{NC} Install manually:")
            _print_install_hints(
                _IMAGEMAGICK_INSTALL_HINTS,
                "https://imagemagick.org/script/download.php",
            )
            return False

    version = _run_command(["magick", "-version"])
    if version.returncode == 0:
        first_line = (
            version.stdout.strip().splitlines()[0] if version.stdout.strip() else ""
        )
        print(f"  Status:   {GREEN}installed{NC}")
        if first_line:
            print(f"  Version:  {DIM}{first_line}{NC}")
    else:
        print(f"  Status:   {GREEN}installed{NC}")

    return True


# --- FFmpeg ---


def _install_ffmpeg() -> bool:
    """Attempt to install FFmpeg based on platform."""
    if IS_MACOS:
        if shutil.which("brew"):
            print(f"    {YELLOW}Installing FFmpeg via Homebrew...{NC}")
            result = subprocess.run(["brew", "install", "ffmpeg"], capture_output=False)
            return result.returncode == 0
        else:
            print(f"    {RED}Homebrew not found.{NC} Install FFmpeg manually:")
            _print_install_hints(
                _FFMPEG_INSTALL_HINTS, "https://ffmpeg.org/download.html"
            )
            return False
    elif IS_LINUX:
        if shutil.which("apt-get"):
            print(f"    {YELLOW}Installing FFmpeg via apt...{NC}")
            result = subprocess.run(
                ["sudo", "apt-get", "install", "-y", "ffmpeg"],
                capture_output=False,
            )
            return result.returncode == 0
        elif shutil.which("dnf"):
            print(f"    {YELLOW}Installing FFmpeg via dnf...{NC}")
            result = subprocess.run(
                ["sudo", "dnf", "install", "-y", "ffmpeg-free"],
                capture_output=False,
            )
            return result.returncode == 0
        else:
            print(f"    {RED}No supported package manager found.{NC}")
            _print_install_hints(
                _FFMPEG_INSTALL_HINTS, "https://ffmpeg.org/download.html"
            )
            return False
    elif IS_WINDOWS:
        if shutil.which("scoop"):
            print(f"    {YELLOW}Installing FFmpeg via scoop...{NC}")
            result = subprocess.run(
                ["scoop", "install", "ffmpeg"], capture_output=False
            )
            return result.returncode == 0
        elif shutil.which("choco"):
            print(f"    {YELLOW}Installing FFmpeg via Chocolatey...{NC}")
            result = subprocess.run(
                ["choco", "install", "ffmpeg", "-y"], capture_output=False
            )
            return result.returncode == 0
        elif shutil.which("winget"):
            print(f"    {YELLOW}Installing FFmpeg via winget...{NC}")
            result = subprocess.run(
                ["winget", "install", "--id", "Gyan.FFmpeg"],
                capture_output=False,
            )
            return result.returncode == 0
        else:
            print(f"    {RED}No package manager found (scoop/choco/winget).{NC}")
            _print_install_hints(
                _FFMPEG_INSTALL_HINTS, "https://ffmpeg.org/download.html"
            )
            return False
    return False


def check_ffmpeg(config_path: Path) -> bool:
    """Check and configure FFmpeg CLI."""
    print(f"\n{BOLD}FFmpeg (ffmpeg / ffprobe):{NC}")

    if not shutil.which("ffmpeg"):
        print(f"  Status:   {RED}NOT INSTALLED{NC}")
        if _confirm("Install FFmpeg now?"):
            if not _install_ffmpeg():
                return False
            if not shutil.which("ffmpeg"):
                print(f"    {RED}ffmpeg still not found after install.{NC}")
                return False
            print(f"    {GREEN}FFmpeg installed successfully.{NC}")
        else:
            print(f"    {DIM}Skipped.{NC} Install manually:")
            _print_install_hints(
                _FFMPEG_INSTALL_HINTS, "https://ffmpeg.org/download.html"
            )
            return False

    version = _run_command(["ffmpeg", "-version"])
    if version.returncode == 0:
        first_line = (
            version.stdout.strip().splitlines()[0] if version.stdout.strip() else ""
        )
        print(f"  Status:   {GREEN}installed{NC}")
        if first_line:
            print(f"  Version:  {DIM}{first_line}{NC}")
    else:
        print(f"  Status:   {GREEN}installed{NC}")

    if not shutil.which("ffprobe"):
        print(f"  ffprobe:  {YELLOW}NOT FOUND{NC} (usually bundled with ffmpeg)")
    else:
        print(f"  ffprobe:  {GREEN}available{NC}")

    return True


# --- Mobile devices (Android / iOS) ---


def _check_adb() -> bool:
    """Check adb; offer a Homebrew install on macOS."""
    if not shutil.which("adb"):
        print(f"  adb:      {RED}NOT INSTALLED{NC}")
        if IS_MACOS and shutil.which("brew") and _confirm(
            "Install Android platform-tools (adb) via Homebrew?"
        ):
            result = subprocess.run(
                ["brew", "install", "android-platform-tools"], capture_output=False
            )
            if result.returncode == 0 and shutil.which("adb"):
                print(f"    {GREEN}adb installed.{NC}")
                return True
        _print_install_hints(
            _ADB_INSTALL_HINTS,
            "https://developer.android.com/tools/releases/platform-tools",
        )
        return False
    version = _run_command(["adb", "version"])
    first = version.stdout.strip().splitlines()[0] if version.stdout.strip() else ""
    print(f"  adb:      {GREEN}installed{NC} {DIM}{first}{NC}")
    return True


def _check_xcode_tools() -> bool:
    """Check Xcode's devicectl/simctl (macOS only)."""
    if not IS_MACOS:
        print(f"  Xcode:    {YELLOW}iOS devices need macOS with Xcode{NC}")
        return False
    devicectl = _run_command(["xcrun", "devicectl", "--version"])
    if devicectl.returncode != 0:
        print(f"  Xcode:    {RED}devicectl not found{NC} — install Xcode 15+ and "
              "run `xcode-select --install`")
        return False
    print(f"  Xcode:    {GREEN}devicectl / simctl available{NC}")
    return True


def _check_axe() -> None:
    """AXe is optional: it adds the UI tree and taps on iOS simulators."""
    if shutil.which("axe"):
        print(f"  AXe:      {GREEN}installed{NC} (iOS simulator UI tree and control)")
        return
    print(f"  AXe:      {YELLOW}not installed{NC} (optional: iOS simulator UI "
          "tree and control)")
    if shutil.which("brew") and _confirm("Install AXe via Homebrew?", default=False):
        subprocess.run(["brew", "install", "cameroncooke/axe/axe"],
                       capture_output=False)


def _check_image_tool() -> None:
    """Screenshots are downscaled with ImageMagick or macOS sips."""
    if shutil.which("magick") or shutil.which("convert"):
        print(f"  Images:   {GREEN}ImageMagick{NC} (screenshot downscaling and crop)")
    elif IS_MACOS:
        print(f"  Images:   {GREEN}sips{NC} (downscaling; install ImageMagick to "
              "crop screenshots)")
    else:
        print(f"  Images:   {YELLOW}no image tool{NC} — screenshots stay full "
              "size; install ImageMagick")


def check_mobile_devices(skills: list[str]) -> bool:
    """Check the device tools needed by the selected mobile skills."""
    print(f"\n{BOLD}Mobile devices ({', '.join(skills)}):{NC}")
    wants_android = bool(
        {SKILL_ANDROID_SCREEN_READER, SKILL_MOBILE_OPERATOR} & set(skills)
    )
    wants_ios = bool({SKILL_IOS_SCREEN_READER, SKILL_MOBILE_OPERATOR} & set(skills))
    ok = True
    if wants_android:
        ok = _check_adb() and ok
    if wants_ios:
        if _check_xcode_tools():
            _check_axe()
        elif SKILL_MOBILE_OPERATOR not in skills:
            ok = False
    _check_image_tool()
    return ok


# --- Git ---


_GIT_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["xcode-select --install", "brew install git"],
    "Linux (Debian/Ubuntu)": ["sudo apt-get install git"],
    "Linux (Fedora/RHEL)": ["sudo dnf install git"],
    "Windows (scoop)": ["scoop install git"],
    "Windows (choco)": ["choco install git"],
    "Windows (winget)": ["winget install --id Git.Git"],
}


def check_git(config_path: Path) -> bool:
    """Check that git CLI is installed and functional."""
    print(f"\n{BOLD}Git (git):{NC}")

    if not shutil.which("git"):
        print(f"  Status:   {RED}NOT INSTALLED{NC}")
        print(f"    {BOLD}Install options:{NC}")
        _print_install_hints(_GIT_INSTALL_HINTS, "https://git-scm.com/downloads")
        return False

    version = _run_command(["git", "--version"])
    if version.returncode == 0:
        first_line = (
            version.stdout.strip().splitlines()[0] if version.stdout.strip() else ""
        )
        print(f"  Status:   {GREEN}installed{NC}")
        if first_line:
            print(f"  Version:  {DIM}{first_line}{NC}")
    else:
        print(f"  Status:   {GREEN}installed{NC}")

    return True


# --- browser-operator ---


_NODE_INSTALL_HINTS: dict[str, list[str]] = {
    "macOS": ["brew install node"],
    "Linux (Debian/Ubuntu)": ["sudo apt-get install nodejs npm"],
    "Linux (Fedora/RHEL)": ["sudo dnf install nodejs npm"],
    "Windows (winget)": ["winget install --id OpenJS.NodeJS.LTS"],
}


def check_browser_operator(config_path: Path) -> bool:
    """Check Node.js >= 18 and npm for the browser-operator Playwright CLI.

    Playwright is installed into the skill cache by the skill's own
    `browser.mjs setup` on first use, and attaching to the user's Chrome
    needs no browser download, so nothing to configure here beyond the JS
    runtime.
    """
    print(f"\n{BOLD}browser-operator (node >= 18 / npm):{NC}")

    if not shutil.which("node"):
        print(f"  Status:   {RED}NOT INSTALLED{NC}")
        _print_install_hints(_NODE_INSTALL_HINTS, "https://nodejs.org/en/download")
        return False

    version = _run_command(["node", "-v"])
    node_version = version.stdout.strip() if version.returncode == 0 else ""
    major = int(node_version.lstrip("v").split(".")[0]) if node_version else 0
    if major < 18:
        print(
            f"  Status:   {RED}node {node_version or '(unknown)'} found, "
            f">= 18 required{NC}"
        )
        _print_install_hints(_NODE_INSTALL_HINTS, "https://nodejs.org/en/download")
        return False

    if not shutil.which("npm"):
        print(f"  Status:   {RED}node {node_version} found but npm NOT FOUND{NC}")
        print(
            f"    {DIM}npm ships with Node.js — reinstall Node.js or check PATH.{NC}"
        )
        return False

    print(f"  Status:   {GREEN}installed{NC}")
    if node_version:
        print(f"  Version:  {DIM}node {node_version}{NC}")
    print(
        f"  {DIM}Playwright installs on first use (browser.mjs setup); attaching to "
        f"an open Chrome needs it on at chrome://inspect/#remote-debugging{NC}"
    )

    return True


# --- Curses multi-select UI ---


def curses_multi_select(
    stdscr: curses.window,
    title: str,
    items: list[str],
    preselected: list[bool] | None = None,
) -> list[int] | None:
    """Interactive multi-select with arrow keys, space, and enter.

    Returns list of selected indices, or None if user cancelled (q/Esc).
    """
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)

    selected = list(preselected) if preselected else [True] * len(items)
    cursor = 0
    scroll_offset = 0
    pending_g = False
    all_item = "Select All / Deselect All"
    total_items = 1 + len(items)

    def draw() -> None:
        nonlocal scroll_offset
        stdscr.clear()
        max_y, max_x = stdscr.getmaxyx()
        stdscr.addstr(0, 0, title, curses.A_BOLD)

        content_start = 3
        # Visual rows: 0 = all-toggle, 1 = separator, 2.. = items.
        total_rows = 2 + len(items)
        visible_lines = max(1, max_y - content_start - 1)  # last row: footer

        hint = "Up/Down move | Space toggle | a all/none | gg/G top/bottom | Enter confirm | q quit"
        if total_rows > visible_lines:
            hint += " | list scrolls"
        try:
            stdscr.addstr(1, 0, hint, curses.color_pair(3))
        except curses.error:
            pass

        # Adjust scroll so the cursor line stays inside the viewport.
        visual_cursor = 0 if cursor == 0 else 2 + (cursor - 1)
        if visual_cursor < scroll_offset:
            scroll_offset = visual_cursor
        elif visual_cursor >= scroll_offset + visible_lines:
            scroll_offset = visual_cursor - visible_lines + 1
        scroll_offset = max(0, min(scroll_offset, total_rows - visible_lines))

        def _row(line: int) -> int | None:
            """Screen row for a visual line, or None if outside the viewport."""
            if scroll_offset <= line < scroll_offset + visible_lines:
                return content_start + (line - scroll_offset)
            return None

        all_selected = all(selected)
        marker = "[x]" if all_selected else "[ ]"
        attr = curses.A_REVERSE if cursor == 0 else 0
        screen_row = _row(0)
        if screen_row is not None:
            try:
                stdscr.addstr(
                    screen_row, 0, f"  {marker}  {all_item}", attr | curses.color_pair(1)
                )
            except curses.error:
                pass

        screen_row = _row(1)
        if screen_row is not None:
            try:
                stdscr.addstr(screen_row, 0, "  " + "-" * 36, curses.color_pair(1))
            except curses.error:
                pass

        for i, item in enumerate(items):
            screen_row = _row(2 + i)
            if screen_row is None:
                continue
            marker = "[x]" if selected[i] else "[ ]"
            attr = curses.A_REVERSE if cursor == i + 1 else 0
            color = curses.color_pair(2) if selected[i] else 0
            try:
                stdscr.addstr(screen_row, 0, f"  {marker}  {item}", attr | color)
            except curses.error:
                pass

        count = sum(selected)
        footer_row = min(content_start + visible_lines, max_y - 1)
        try:
            stdscr.addstr(
                footer_row,
                0,
                f"  {count}/{len(items)} selected",
                curses.color_pair(3),
            )
        except curses.error:
            pass

        stdscr.refresh()

    while True:
        draw()
        key = stdscr.getch()

        if pending_g:
            pending_g = False
            if key == ord("g"):
                cursor = 0
                continue
        if key == curses.KEY_UP or key == ord("k"):
            cursor = (cursor - 1) % total_items
        elif key == curses.KEY_DOWN or key == ord("j"):
            cursor = (cursor + 1) % total_items
        elif key == ord("g"):
            pending_g = True
        elif key == ord("G"):
            cursor = total_items - 1
        elif key == ord(" "):
            if cursor == 0:
                new_val = not all(selected)
                selected = [new_val] * len(items)
            else:
                selected[cursor - 1] = not selected[cursor - 1]
        elif key == ord("a"):
            new_val = not all(selected)
            selected = [new_val] * len(items)
        elif key in (curses.KEY_ENTER, 10, 13):
            return [i for i, s in enumerate(selected) if s]
        elif key in (ord("q"), 27):
            return None


def select_skills_interactive() -> list[str] | None:
    """Launch curses UI to select skills to check. Returns skill names or None."""
    indices = curses.wrapper(
        curses_multi_select,
        "Select skills to check:",
        CHECKABLE_SKILLS,
        [True] * len(CHECKABLE_SKILLS),
    )
    if indices is None:
        return None
    return [CHECKABLE_SKILLS[i] for i in indices]


# --- Main ---


def main() -> None:
    skills = sys.argv[1:]
    if not skills:
        skills_selection = select_skills_interactive()
        if skills_selection is None or len(skills_selection) == 0:
            print("No skills selected. Aborted.")
            return
        skills = skills_selection

    needs_config = any(s in skills for s in CHECKABLE_SKILLS)

    if not needs_config:
        return

    config_path = _detect_shell_config()
    print(f"\n{BOLD}=== Skills Dependency Check ==={NC}")
    if config_path == WINDOWS_USER_ENV:
        print(f"  Credentials saved to: {DIM}Windows user environment{NC}")
    else:
        print(f"  Shell config: {DIM}{config_path}{NC}")

    all_configured = True

    if (
        SKILL_GIT_REPO_READER in skills
        or SKILL_CODE_REVIEW_STAGED in skills
        or SKILL_BRANCH_DIFF_REVIEW in skills
        or SKILL_REPO_BASELINE in skills
        or SKILL_GH_OPERATIONS in skills
        or SKILL_CODE_REVIEW_PR in skills
        or SKILL_PR_CREATE in skills
    ):
        if not check_git(config_path):
            all_configured = False

    if (
        SKILL_GH_OPERATIONS in skills
        or SKILL_CODE_REVIEW_PR in skills
        or SKILL_PR_CREATE in skills
    ):
        if not check_gh_operations(config_path):
            all_configured = False

    if SKILL_JIRA in skills or SKILL_CONFLUENCE in skills:
        if not check_atlassian(config_path, skills):
            all_configured = False

    if SKILL_NOTION in skills:
        if not check_notion(config_path):
            all_configured = False

    if SKILL_JENKINS in skills:
        if not check_jenkins(config_path):
            all_configured = False

    if SKILL_FIGMA in skills:
        if not check_figma(config_path):
            all_configured = False

    if SKILL_GLEAN in skills:
        if not check_glean(config_path):
            all_configured = False

    if SKILL_TRELLO in skills:
        if not check_trello(config_path):
            all_configured = False

    openpyxl_users = [
        name for name in (SKILL_EXCEL, SKILL_STORY_POINT_ESTIMATE) if name in skills
    ]
    if openpyxl_users:
        if not check_excel(config_path, label=" + ".join(openpyxl_users)):
            all_configured = False

    if SKILL_PDF in skills:
        if not check_pdf(config_path):
            all_configured = False

    if SKILL_WORD in skills:
        if not check_word(config_path):
            all_configured = False

    if SKILL_MD_TO_PDF in skills:
        if not check_md_to_pdf(config_path):
            all_configured = False

    if SKILL_QRCODE in skills:
        if not check_qrcode(config_path):
            all_configured = False

    if SKILL_IMAGEMAGICK in skills:
        if not check_imagemagick(config_path):
            all_configured = False

    if SKILL_FFMPEG in skills:
        if not check_ffmpeg(config_path):
            all_configured = False

    if SKILL_BROWSER_OPERATOR in skills:
        if not check_browser_operator(config_path):
            all_configured = False

    mobile_skills = [
        name
        for name in (
            SKILL_ANDROID_SCREEN_READER,
            SKILL_IOS_SCREEN_READER,
            SKILL_MOBILE_OPERATOR,
        )
        if name in skills
    ]
    if mobile_skills:
        if not check_mobile_devices(mobile_skills):
            all_configured = False

    print()
    if all_configured:
        if config_path == WINDOWS_USER_ENV:
            apply_hint = "Open a new terminal to apply changes."
        else:
            apply_hint = f"Run {BOLD}source {config_path}{NC} to apply changes."
        print(f"{GREEN}All dependencies configured.{NC} {apply_hint}")
        print(
            f"  {DIM}Skill scripts load credentials from your shell config "
            f"themselves when an agent's shell lacks them.{NC}"
        )
    else:
        print(
            f"{YELLOW}Some dependencies are missing.{NC} "
            f"Run {BOLD}skills-check{NC} again after configuring them."
        )


if __name__ == "__main__":
    main()

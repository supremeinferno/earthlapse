"""What action.yml runs in someone's repository on GitHub: make the timelapse, show it in README.md
and commit both."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from earthlapse.cli import main as earthlapse

WEBSITE = "https://supremeinferno.github.io/earthlapse/"
CAPTION = "from space, one satellite picture a year"
BOT = ["-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]


def setting(name: str) -> str:
    return os.environ.get(f"INPUT_{name}", "").strip()


def fail(message: str, code: int = 2) -> int:
    print(f"::error title=earthlapse::{message}")  # GitHub shows it on the run's own page too
    return code


def command() -> list[str]:
    """What to ask of earthlapse. With equals signs, since a latitude can start with a minus."""
    options = {"size": "SIZE", "months": "MONTHS", "from": "FROM", "width": "WIDTH", "center": "CENTER", "out": "FILE"}
    given = [f"--{option}={setting(name)}" for option, name in options.items() if setting(name)]
    return ["timelapse", *given, "--", setting("PLACE")]


def with_picture(readme: str, place: str, picture: str) -> str:
    """README.md with the timelapse in it: at its end the first time, later wherever the owner moved it."""
    name = re.sub(r"([\\`*_\[\]<>&])", r"\\\1", " ".join(place.split()))
    line = f"[![{name} {CAPTION}]({quote(picture)})]({WEBSITE})"
    ours = re.compile(rf"\[!\[(?:\\.|[^\\\[\]\n])* {CAPTION}\]\({re.escape(quote(picture))}\)\]\({re.escape(WEBSITE)}\)")
    if ours.search(readme):
        return ours.sub(lambda _: line, readme)  # the place may be another one now
    if picture in readme or quote(picture) in readme:
        return readme  # the owner shows it in a way of their own
    end = "\r\n" if "\r\n" in readme else "\n"
    return (readme.rstrip("\r\n") + 2 * end if readme.strip() else "") + line + end


def show(place: str, picture: str) -> list[str]:
    """Put the timelapse into README.md. Returns the file it wrote, if any."""
    readmes = [path for path in Path().iterdir() if path.stem.lower() == "readme" and path.is_file()]
    markdown = [path for path in readmes if path.suffix.lower() == ".md"]
    if readmes and not markdown:  # a new README.md would push the old one aside
        print(f"::notice title=earthlapse::{readmes[0]} isn't Markdown, so it stays as it is. The timelapse is in {picture}.")
        return []
    readme = markdown[0] if markdown else Path("README.md")
    before = readme.read_bytes().decode("utf-8", "surrogateescape") if markdown else ""
    readme.write_bytes(with_picture(before, place, picture).encode("utf-8", "surrogateescape"))
    return [readme.name]


def git(*command: str, check: bool = True) -> bool:
    return subprocess.run(["git", *command], check=check).returncode == 0


def commit(files: list[str], message: str) -> int:
    git("add", "--force", "--", *files)  # even if .gitignore leaves out pictures
    if git("diff", "--cached", "--quiet", "--", *files, check=False):
        print("Nothing has changed since the last time.")
        return 0
    git(*BOT, "commit", "--quiet", "-m", message, "--", *files)
    for _ in range(3):  # someone may have pushed meanwhile
        if git("push", check=False):
            return 0
        git(*BOT, "pull", "--rebase", "--autostash", check=False)
    return fail("The timelapse is ready, but it couldn't be pushed. The lines above say why.", 1)


def main() -> int:
    place, picture = setting("PLACE"), PurePosixPath(setting("FILE"))
    keep = setting("COMMIT").lower() != "false"
    if not place:
        return fail("Give the name of the place, for example: Patiala")
    if picture.suffix.lower() not in (".webp", ".gif") or picture.is_absolute() or ".." in picture.parts:
        return fail("file has to be a .webp or .gif inside the repository, for example: earthlapse.webp")
    if keep and not Path(".git").exists():
        return fail("There is no repository here yet: put the step actions/checkout before this one")

    code = earthlapse(command())
    if code:
        return fail("The timelapse couldn't be made. The lines above say why.", code)
    files = [str(picture), *show(place, str(picture))]
    return commit(files, f"{place} from space, one picture a year") if keep else 0


if __name__ == "__main__":
    sys.exit(main())

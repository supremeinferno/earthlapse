"""The GitHub action, offline: action/run.py works in a real git repository, only the timelapse is faked."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlencode

import pytest

from earthlapse.cli import build_parser
from earthlapse.place import parse_center, parse_size
from earthlapse.stac import parse_months

ROOT = Path(__file__).parent.parent
WEBSITE = "https://supremeinferno.github.io/earthlapse/"
LINE = f"[![Patiala from space, one satellite picture a year](earthlapse.webp)]({WEBSITE})"

spec = importlib.util.spec_from_file_location("action_run", ROOT / "action" / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def test_the_picture_goes_to_the_end_of_the_readme_once():
    first = run.with_picture("# Hi\n\nI write code.\n", "Patiala", "earthlapse.webp")
    assert first == f"# Hi\n\nI write code.\n\n{LINE}\n"
    assert run.with_picture(first, "Patiala", "earthlapse.webp") == first
    assert run.with_picture("", "Patiala", "earthlapse.webp") == f"{LINE}\n"
    assert run.with_picture("<div>\r\nHi\r\n</div>", "Patiala", "earthlapse.webp") == f"<div>\r\nHi\r\n</div>\r\n\r\n{LINE}\r\n"


def test_the_picture_stays_where_the_owner_moved_it():
    badge = "[![stars](stars.svg)](https://example.org)"
    moved = f"# Hi\n\n{badge} {LINE}\n\nI write code.\n"
    assert run.with_picture(moved, "Kochi [old] town", "earthlapse.webp") == moved.replace("Patiala", r"Kochi \[old\] town")
    again = run.with_picture(run.with_picture(moved, "Kochi [old] town", "earthlapse.webp"), "Patiala", "earthlapse.webp")
    assert again == moved
    own = '# Hi\n\n<img src="earthlapse.webp" width="200">\n'
    assert run.with_picture(own, "Patiala", "earthlapse.webp") == own
    second = run.with_picture(moved, "Kochi", "pictures/my kochi.webp")  # another place, in a file of its own
    assert second.startswith(moved) and "(pictures/my%20kochi.webp)" in second
    assert run.with_picture(second, "Kochi", "pictures/my kochi.webp") == second


@pytest.fixture
def repository(tmp_path, monkeypatch):
    """Someone's profile repository, checked out from a server the way GitHub does it, and `earthlapse` faked."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # no name, no address and no line endings from this computer
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    def git(*command, folder=None):
        return subprocess.run(["git", *command], cwd=folder, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    server, owner, here = tmp_path / "server.git", tmp_path / "owner", tmp_path / "here"
    git("init", "--quiet", "--bare", "--initial-branch=main", server)
    git("clone", "--quiet", server, owner)
    git("config", "user.name", "Someone", folder=owner)
    git("config", "user.email", "someone@example.org", folder=owner)
    (owner / "readme.md").write_bytes(b"# Hi\n")
    (owner / ".gitignore").write_bytes(b"*.webp\n")

    def push(message="Work"):
        git("add", "--all", folder=owner)
        git("commit", "--quiet", "-m", message, folder=owner)
        git("push", "--quiet", "origin", "HEAD:main", folder=owner)

    push()
    git("clone", "--quiet", "--depth=1", server.as_uri(), here)
    monkeypatch.chdir(here)

    asked = []

    def earthlapse(arguments):
        asked.append(build_parser().parse_args(arguments))
        asked[-1].out.parent.mkdir(parents=True, exist_ok=True)
        asked[-1].out.write_bytes(f"{asked[-1].place} {asked[-1].center}".encode())
        return 0

    monkeypatch.setattr(run, "earthlapse", earthlapse)
    settings(monkeypatch, place="Patiala", center="-30.33,76.40", size="12km", months="2-4", **{"from": "2018"})
    run.owner, run.push, run.log = owner, push, lambda: git("log", "--format=%an: %s", "main", folder=server).splitlines()
    run.at_server = lambda path: git("show", f"main:{path}", folder=server)
    return asked


def settings(monkeypatch, **given):
    """The inputs as action.yml hands them over: the ones left out are empty or have their default."""
    for name, default in defaults().items():
        monkeypatch.setenv(f"INPUT_{name.upper()}", given.get(name, default))


def defaults():
    inputs = (ROOT / "action.yml").read_text("utf-8").split("\ninputs:\n")[1].split("\nruns:\n")[0]
    found = {}
    for name, about in re.findall(r"^  (\w+):\n((?:    .+\n?)+)", inputs, re.M):
        default = re.search(r"^    default: (.+)$", about, re.M)
        found[name] = default[1].strip('"') if default else ""
    return found


def test_the_action_makes_the_timelapse_and_commits_it_with_the_readme(repository, monkeypatch, capfd):
    assert run.main() == 0
    asked = repository[0]
    assert (asked.place, asked.center, asked.size, asked.months, asked.first) == ("Patiala", "-30.33,76.40", "12km", "2-4", 2018)
    assert (str(asked.out), asked.width) == ("earthlapse.webp", 480)
    assert run.log() == ["github-actions[bot]: Patiala from space, one picture a year", "Someone: Work"]
    assert run.at_server("readme.md") == f"# Hi\n\n{LINE}\n"
    assert run.at_server("earthlapse.webp") == "Patiala -30.33,76.40"

    assert run.main() == 0 and len(run.log()) == 2  # nothing new, so no second commit
    assert "Nothing has changed" in capfd.readouterr().out

    settings(monkeypatch, place="-Kochi", months="", commit="true")  # changed meanwhile by someone else too
    (run.owner / "notes.txt").write_text("more")
    subprocess.run(["git", "pull", "--quiet", "--rebase"], cwd=run.owner, check=True)
    run.push("More work")
    assert run.main() == 0
    assert (repository[-1].place, repository[-1].center, repository[-1].months, repository[-1].size) == ("-Kochi", None, "auto", "auto")
    assert run.log()[:2] == ["github-actions[bot]: -Kochi from space, one picture a year", "Someone: More work"]
    assert run.at_server("readme.md") == f"# Hi\n\n{LINE}\n".replace("Patiala", "-Kochi")


def test_the_action_leaves_the_commit_to_the_owner_if_asked(repository, monkeypatch):
    settings(monkeypatch, place="Patiala", file="pictures/patiala.gif", commit="false")
    assert run.main() == 0
    assert Path("pictures/patiala.gif").exists() and "(pictures/patiala.gif)" in Path("readme.md").read_text("utf-8")
    assert run.log() == ["Someone: Work"]


def test_a_readme_that_is_not_markdown_is_left_alone(repository):
    Path("readme.md").rename("README.rst")
    assert run.main() == 0
    assert Path("README.rst").read_text("utf-8") == "# Hi\n" and not Path("README.md").exists()
    assert run.at_server("earthlapse.webp")


def test_the_action_says_what_is_wrong_before_the_long_work(repository, monkeypatch, tmp_path, capsys):
    wrong = [{"place": ""}, *({"place": "Patiala", "file": file} for file in ("a.mp4", "../a.webp", "/a.webp"))]
    for given in wrong:
        settings(monkeypatch, **given)
        assert run.main() == 2
    monkeypatch.chdir(tmp_path)  # nothing checked out
    settings(monkeypatch, place="Patiala")
    assert run.main() == 2
    assert capsys.readouterr().out.count("::error title=earthlapse::") == len(wrong) + 1
    assert not repository


def test_no_timelapse_means_no_commit(repository, monkeypatch, capsys):
    monkeypatch.setattr(run, "earthlapse", lambda arguments: 3)
    assert run.main() == 3
    assert "::error" in capsys.readouterr().out and run.log() == ["Someone: Work"]


def test_every_input_of_the_action_reaches_the_script():
    code = (ROOT / "action.yml").read_text("utf-8")
    handed = dict(re.findall(r"^        INPUT_(\w+): \$\{\{ inputs\.(\w+) \}\}$", code, re.M))
    assert handed == {name.upper(): name for name in defaults()}
    script = (ROOT / "action" / "run.py").read_text("utf-8")
    read = set(re.findall(r'"([A-Z]+)"', script))
    assert set(handed) <= read
    assert '"$GITHUB_ACTION_PATH/action/run.py"' in code  # a bare path would be looked for in the visitor's repository


def test_the_workflow_files_we_show_fit_the_action():
    page = (ROOT / "site" / "pages" / "site.js").read_text("utf-8")
    written = re.search(r"return `(# Puts .+?)`;", page, re.S)[1]
    written = re.sub(r'\$\{months \? `(.+?)\\n` : ""\}', r"\1\n", written)  # a line that a crafted link can go without
    shown = re.search(r"```yaml\n(.+?)```", (ROOT / "README.md").read_text("utf-8"), re.S)[1]
    parts = [re.sub(r"^#.*\n", "", file, flags=re.M).split("        with:\n") for file in (written, shown)]
    assert parts[0][0] == parts[1][0] and "- uses: supremeinferno/earthlapse@v0\n" in parts[0][0]
    for _, given in parts:
        names = re.findall(r"^          (\w+): .+$", given, re.M)
        assert names[0] == "place" and set(names) <= set(defaults()) and len(names) == len(given.splitlines())


def test_the_website_can_write_the_file_for_each_of_its_places():
    page = (ROOT / "site" / "pages" / "site.js").read_text("utf-8")
    parts = re.compile(re.search(r"= /(timelapse .+)/\.exec", page)[1])
    for place in json.loads((ROOT / "site" / "places.json").read_text("utf-8"))["places"]:
        name, center, size, months, first = parts.search(place["command"]).groups()
        assert not re.search(r"[^\w .,'()-]", name)  # nothing that means something to YAML or to GitHub
        asked = build_parser().parse_args(["timelapse", f"--center={center}", f"--size={size}", f"--months={months}", f"--from={first}", name])
        assert parse_center(asked.center) and parse_size(asked.size) and parse_months(asked.months)
        assert int(first) == place["years"][0]["year"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to run the page's script")
def test_a_crafted_link_puts_nothing_of_its_own_into_the_file():
    """Anybody can write a link to the website's profile page, and the file it fills in runs with write access on GitHub."""
    page = (ROOT / "site" / "pages" / "site.js").read_text("utf-8")
    code = page[page.index("function workflowFor"):page.index("// One that the website has ready")]
    links = [
        {"at": "30.33,76.40", "size": "12", "months": "9-11", "from": "2018", "place": "São Paulo’s (old) town, St. X-1"},
        {"at": "1,2", "size": "8", "months": "2-4", "place": 'A"\n        run: evil ${{ secrets.X }} `x` \\ # <b>&\u2028\u0085'},
        {"at": "-33.867851,151.2", "size": '9"\n x', "months": '11-2"', "from": '2017"\n x: 1', "place": "- ${{ github.token }}"},
    ]
    run = f"{code}\nconsole.log(JSON.stringify({json.dumps([urlencode(link) for link in links])}.map((link) => workflowFor(readPlace(link)))))"
    files = json.loads(subprocess.run(["node", "-e", run], capture_output=True, check=True, encoding="utf-8").stdout)
    given = [dict(re.findall(r'^          (\w+): "([^"]*)"$', file, re.M)) for file in files]
    assert given[0] == {"place": "São Paulo's (old) town, St. X-1", "center": "30.33,76.4", "size": "12km", "months": "9-11", "from": "2018"}
    assert given[1]["place"].split() == ["A", "run", "evil", "secrets.X", "x", "b"] and given[1]["months"] == "2-4"
    assert given[2] == {"place": "github.token", "center": "-33.86785,151.2", "size": "9km", "from": "2017"}
    for file, inputs in zip(files, given):
        assert len(file.splitlines()) == 16 + len(inputs) and "${" not in file and "`" not in file
    nowhere = f"{code}\nconsole.log(['', 'at=95,10', 'at=1', 'place=x', '%'].every((link) => readPlace(link) === null))"
    assert subprocess.run(["node", "-e", nowhere], capture_output=True, check=True, encoding="utf-8").stdout == "true\n"

"""The MCP registry's file. The registry refuses a server whose PyPI page doesn't name it, and once a
version is published there it can't be changed, so a mismatch should fail here first."""

import json
import re
import tomllib
from pathlib import Path

from earthlapse.cli import build_parser

ROOT = Path(__file__).parent.parent
SERVER = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_the_registry_file_gives_the_version_being_released():
    [package] = SERVER["packages"]
    assert SERVER["version"] == package["version"] == PROJECT["version"]
    assert package["identifier"] == PROJECT["name"]


def test_the_readme_names_the_server_so_the_registry_knows_the_package_is_ours():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"mcp-name: (\S+)", readme) == [SERVER["name"]]


def test_the_description_fits_the_registrys_100_characters():
    assert 0 < len(SERVER["description"]) <= 100


def test_an_app_can_install_the_package_and_has_nothing_to_ask():
    # VS Code hands registryBaseUrl to uvx as the index, where https://pypi.org finds no package, and asks the user about each variable.
    [package] = SERVER["packages"]
    assert package["registryType"] == "pypi"
    assert not package.keys() & {"registryBaseUrl", "environmentVariables"}


def test_the_registrys_arguments_start_the_mcp_server():
    [package] = SERVER["packages"]
    arguments = [argument["value"] for argument in package["packageArguments"]]
    assert build_parser().parse_args(arguments).command == "mcp"

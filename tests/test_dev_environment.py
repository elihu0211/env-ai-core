import re
import tomllib
from pathlib import Path

_PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"
_SELF_REFERENCE = re.compile(r"rag-ocr-core\[(.+)\]")


def test_dev_group_installs_every_extra() -> None:
    """dev group 沒涵蓋到的 extra，下一次 uv sync 會把它移出 .venv。"""
    config = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    extras = config["project"]["optional-dependencies"]
    pending = list(config["dependency-groups"]["dev"])
    reached: set[str] = set()
    while pending:
        if match := _SELF_REFERENCE.fullmatch(pending.pop()):
            for name in match[1].split(","):
                reached.add(name)
                pending.extend(extras[name])
    assert reached == set(extras)

"""Accept only variations of the local proxy. Never execute uploaded policies or URLs."""

import io
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "apigee"
ENDPOINT = "apiproxy/proxies/default.xml"


def template(name, base):
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,62}", name) or not re.fullmatch(
        r"/[a-zA-Z][a-zA-Z0-9_-]{0,62}", base
    ):
        raise ValueError("Invalid proxy name or base path")
    return {
        p.relative_to(ROOT).as_posix().replace("employee-api", name): p.read_text()
        .replace('name="employee-api"', f'name="{name}"')
        .replace("<BasePath>/hr</BasePath>", f"<BasePath>{base}</BasePath>")
        for p in (ROOT / "apiproxy").rglob("*.xml")
    }


def bundle(name, base):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for filename, xml in template(name, base).items():
            z.writestr(filename, xml)
    return data.getvalue()


def check(name, data):
    if len(data) > 262144:
        raise ValueError()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries = [e for e in z.infolist() if not e.is_dir()]
        if len(entries) > 24 or any(
            e.file_size > 32768 or e.compress_type not in (0, 8) for e in entries
        ):
            raise ValueError()
        files = {e.filename: z.read(e).decode("utf-8").replace("\r\n", "\n") for e in entries}
    m = re.search(r"<BasePath>([^<]+)</BasePath>", files.get(ENDPOINT, ""))
    if not m or len(files) != len(entries) or files != template(name, m[1]):
        raise ValueError()
    return m[1]

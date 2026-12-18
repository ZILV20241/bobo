"""Build the installable ZIP from an explicit allowlist, never local credentials."""
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "extension"
ASSETS = {
    "/rules/engine.js": "shared/qa-engine.js",
    "/rules/config.js": "data/qa-config.js",
}


def package() -> bytes:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    files = {
        "manifest.json", "duck.svg", "game-skin.css", "background.js",
        "shared/semantic-client.js", "shared/outbox.js", "sidepanel/sidepanel.js",
        "sidepanel/sidepanel.html", "sidepanel/sidepanel.css",
    }
    for script in manifest["content_scripts"]:
        files.update(script["js"])
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            if name == "data/deployment-config.js":
                settings = {
                    "preconfigured": True, "hidePagePanel": True, "hideModelSettings": True,
                    "bpo": {"enabled": True, "endpoint": "http://127.0.0.1:8767"},
                    "model": {"enabled": False},
                }
                archive.writestr(name, "globalThis.QA_DEPLOYMENT_CONFIG = " + json.dumps(settings) + ";")
            else:
                archive.write(ROOT / name, name)
    return output.getvalue()

"""Offline provenance check for the inactive expansion packet. No cluster client."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHART_PATH = Path("socialNetwork/helm-chart/socialnetwork")
RENDER_DIGEST = "ba5ca1f2863ed4e89e8c4e79e5b9007aabfed38dbe094e68c0d28d2510812b66"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(test, message):
    if not test:
        raise ValueError(message)


def verify(chart, rendered):
    lock = json.loads((ROOT / "infra/socialnetwork/source.lock.json").read_bytes())
    # The saved fixture includes the project's reviewed Pod-policy patch. Reverse
    # it in a temporary copy of just its two public template inputs.
    with tempfile.TemporaryDirectory() as tmp:
        pristine = Path(tmp) / CHART_PATH
        (pristine / "templates").mkdir(parents=True)
        for template in ("_baseDeployment.tpl", "_baseNginxDeployment.tpl"):
            path = Path("templates") / template
            shutil.copyfile(chart / path, pristine / path)
        subprocess.run(["patch", "--batch", "--silent", "--fuzz=0", "-R", "-p1", "-i",
                        str(ROOT / "infra/socialnetwork/pod-policy.patch")], cwd=tmp, check=True)
        tree = hashlib.sha256()
        for file in sorted(chart.rglob("*")):
            require(not file.is_symlink(), "unexpected link in chart")
            if file.is_file():
                relative = file.relative_to(chart)
                original = pristine / relative
                source = original if original.is_file() else file
                tree.update(f"{sha(source.read_bytes())}  {relative}\n".encode())
        require(tree.hexdigest() == lock["chart_tree_sha256"], "upstream chart tree changed")
    raw = rendered.read_bytes()
    require(sha(raw) == RENDER_DIGEST, "reviewed P2 render changed")
    resources = {}
    for obj in yaml.safe_load_all(raw):
        if obj and obj["kind"] in {"Deployment", "ConfigMap", "Service"}:
            key = (obj["kind"], obj["metadata"]["name"])
            require(key not in resources, "ambiguous chart resource")
            resources[key] = obj
    return resources, {"revision": lock["revision"], "chart_tree_sha256": tree.hexdigest(),
                       "render_sha256": sha(raw)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patched_chart", type=Path)
    parser.add_argument("saved_render", type=Path)
    args = parser.parse_args()
    resources, identities = verify(args.patched_chart, args.saved_render)
    print(json.dumps(dict(identities, rendered_deployments=sum(
        kind == "Deployment" for kind, _ in resources)), sort_keys=True))


if __name__ == "__main__":
    main()

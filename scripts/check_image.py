"""Static checks stay separate from an explicit candidate image build."""
from pathlib import Path
import json
import re
import subprocess as sp
import xml.etree.ElementTree as ET


def plan(src, target):
    if target not in ("pi4", "q6a"):
        raise ValueError("choose pi4 or q6a")
    profile = json.loads((src / f"meta-ivx-bsp/targets/{target}.json").read_text())
    reference = ET.parse(src / "agl/vimba_22.0.1.xml")
    remotes = {r.attrib["name"]: r.attrib["fetch"] for r in reference.findall("remote")}
    projects = json.loads((src / "meta-ivx/release/vimba-22.0.1.json").read_text())
    expected = {}
    for project in reference.findall("project"):
        path = project.attrib["path"]
        if Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError(f"unsafe project path {path}")
        expected[path] = remotes[project.get("remote", "agl")] + project.attrib["name"]
    if expected.keys() != projects.keys():
        raise ValueError("upstream project inventory changed")
    for path, url in expected.items():
        pin = projects[path]
        if pin["remote"] != url or not re.fullmatch("[0-9a-f]{40}", pin["sha"]):
            raise ValueError(f"invalid project lock for {path}")
    if target == "q6a":
        checks = {
            "radxa/conf/layer.conf": 'BBFILE_COLLECTIONS += "qcom"',
            "meta-qcom/conf/layer.conf": 'BBFILE_COLLECTIONS += "qcom"',
            "firmware-mixin/conf/layer.conf": '"lts-linux-firmware-mixin"',
            f"radxa/conf/machine/{profile['machine']}.conf": profile["dtb"],
        }
        for file, evidence in checks.items():
            if evidence not in (src / file).read_text():
                raise ValueError(f"review vendor metadata again at {file}")
    return profile, projects


def image(src, target, build, fetch_layers, checkout, verify):
    profile, projects = plan(src, target)
    print(json.dumps(profile, indent=2), flush=True)
    if target == "q6a" or profile["status"] != "reference":
        if build or fetch_layers:
            raise ValueError("BLOCKED: no qualified AGL composition for this board")
        return
    if not (build or fetch_layers):
        return
    layers = src.parent / "agl-tree"
    for path, pin in sorted(projects.items()):
        (checkout if fetch_layers else verify)(layers / path, pin)
    if build:
        sp.run(["bash", "scripts/bitbake-pi4", layers, src, profile["setup"],
                profile["machine"], profile["image"], *profile["features"]], check=True)

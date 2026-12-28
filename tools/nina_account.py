#!/usr/bin/env python3
"""Nina's test account and a finished image: look whether one is in it, or lay it into an image that was built without keys (IVX_KEYLESS).

    nina_account.py look IMAGE...                               ends with 1 when any file is in Nina's .config
    nina_account.py lay LIST SOURCE UNKEYED OUT                 IVX_KEYED_DIRS: the only folders that OUT may be in, by colons

IMAGE, UNKEYED: a raw disk, that disk packed with zstd, or a vmdk; OUT is raw. LIST is the local list of private layers, whose IVX_NINA_FILES names the
files by their places in SOURCE. Neither LIST nor SOURCE is in a repository, and no name or content of theirs is ever printed.

`lay` writes the data partition alone. OUT is there only when: every byte outside that partition is the same; everything that was in it has the same
type, mode, owner, size and content; and what is new is .config, its folders (0700) and just those files (0600), of Nina's user, each byte-equal to
its source. A keyed image is a secret. A run that was killed leaves its work folder, .lay.*: the next one removes it first.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path, PurePath

KEYLESS = Path("/etc/ivx/keyless")          # a machine that holds no account's keys
PLACES = ("/nina/.config", "/var/lib/nina/.config", "/data/nina/.config")      # on the data partition; on a disk without one; what that is made of
CHUNK = 1 << 22


def tool(name):
    return shutil.which(name, path=os.environ.get("PATH", "") + ":/usr/sbin:/sbin") or sys.exit(f"STOP: no {name} here")


def raw(image, to):
    if image.name.endswith(".zst"):
        with to.open("wb") as f:
            sp.run([tool("zstd"), "-qdc", image], stdout=f, check=True)
    elif image.name.endswith(".vmdk"):
        sp.run([tool("qemu-img"), "convert", "-O", "raw", image, to], check=True)
    else:
        shutil.copyfile(image, to)


def partitions(disk):
    """the ext file systems of a disk: (label, first byte, length)"""
    found = []
    for p in json.loads(sp.check_output([tool("sfdisk"), "-J", disk]))["partitiontable"]["partitions"]:
        head = sp.run([tool("dumpe2fs"), "-h", f"{disk}?offset={p['start'] * 512}"], capture_output=True, text=True)
        if head.returncode == 0:
            label = re.search(r"volume name:\s+(\S+)", head.stdout)
            found.append((label[1] if label else "", p["start"] * 512, p["size"] * 512))
    return found


def debugfs(disk, commands, write=False):
    r = sp.run([tool("debugfs"), *(["-w"] if write else []), "-f", "-", disk], input="\n".join(commands) + "\n", capture_output=True, text=True)
    return r.stdout, "\n".join(line for line in r.stderr.splitlines() if not line.startswith("debugfs 1."))


def listed(disk, top="/"):
    """{path: [mode, uid, gid, size]} of everything below TOP; a folder's size is left out"""
    seen, todo = {}, [top]
    while todo:
        folder = todo.pop()
        for line in debugfs(disk, [f'ls -p "{folder}"'])[0].splitlines():
            x = line.split("/")
            if len(x) < 8 or not x[1].isdigit() or x[1] == "0" or x[5] in (".", ".."):
                continue
            path = folder.rstrip("/") + "/" + x[5]
            seen[path] = [x[2], x[3], x[4], x[6]]
            if x[2].startswith("04"):
                seen[path][3] = ""
                todo.append(path)
    return seen


def with_content(disk, work):
    seen = listed(disk)
    files = [p for p, x in seen.items() if x[0].startswith("10")]
    work.mkdir()
    debugfs(disk, [f'dump "{p}" "{work / str(i)}"' for i, p in enumerate(files)])
    for i, p in enumerate(files):
        seen[p].append(hashlib.sha256((work / str(i)).read_bytes()).hexdigest())
    return seen


def held(disk):
    """how many files are in Nina's .config, wherever a car or its image has it. A disk on which no file system is found is none that was looked at."""
    parts = partitions(disk)
    if not parts:
        raise ValueError("no file system is found in it")
    return sum(not x[0].startswith("04") for _, at, _ in parts for place in PLACES for x in listed(f"{disk}?offset={at}", place).values())


def look(images):
    wrong = 0
    for image in map(Path, images):
        for old in image.resolve().parent.glob(".look.*"):
            shutil.rmtree(old)
        with tempfile.TemporaryDirectory(prefix=".look.", dir=image.resolve().parent) as t:
            disk = Path(t) / "disk"
            raw(image, disk)
            n = held(disk)
        print(f"{image.name}: {n or 'no'} file{'' if n == 1 else 's'} in Nina's .config")
        wrong += bool(n)
    return wrong


def outside(disk, at, size):
    digest = hashlib.sha256()
    with disk.open("rb") as f:
        left = at
        while left:
            block = f.read(min(left, CHUNK))
            digest.update(block)
            left -= len(block)
        f.seek(at + size)
        while block := f.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def lay(listing, source, image, out, work):
    names = sorted({n for p in json.loads(listing.read_text()).values() for n in p.get("settings", {}).get("IVX_NINA_FILES", "").split()})
    if not names or any(n.startswith("/") or ".." in n.split("/") or re.search(r"[^\w./-]", n) for n in names):
        raise ValueError("the list of files is empty or not as expected")
    if any(not (source / n).is_file() or (source / n).is_symlink() for n in names):
        raise ValueError("a file of the list is not there")
    disk, before, after = work / "disk", work / "before", work / "after"
    raw(image, disk)
    if held(disk):
        raise ValueError("there is something in her .config already: this is no unkeyed image")
    data = [(at, size) for label, at, size in partitions(disk) if label == "data"]
    if len(data) != 1:
        raise ValueError("no one data partition")
    at, size = data[0]
    with disk.open("rb") as f, before.open("wb") as o:
        f.seek(at)
        left = size
        while left:
            block = f.read(min(left, CHUNK))
            o.write(block)
            left -= len(block)
    shutil.copyfile(before, after)
    was = with_content(before, work / "was")
    mode, uid, gid, _ = was.get("/nina", ["", "0", "", ""])
    if uid == "0" or mode != "040700":
        raise ValueError("Nina's folder is not there, or not hers alone")
    label = re.search(r'"(.*?)(\\000)?"', debugfs(before, ["ea_get /nina security.selinux"])[0])
    top = PurePath("/nina/.config")
    folders = sorted(str(f) for f in {top} | {top / d for n in names for d in PurePath(n).parents} if str(f) not in was)
    todo = [c for f in folders for c in (f'mkdir "{f}"', f'sif "{f}" mode 040700')]
    todo += [c for n in names for c in (f'write "{source / n}" "{top / n}"', f'sif "{top / n}" mode 0100600')]
    for p in [*folders, *(str(top / n) for n in names)]:
        todo += [f'sif "{p}" uid {uid}', f'sif "{p}" gid {gid}']
        todo += [f'ea_set "{p}" security.selinux "{label[1]}\\000"'] if label else []
    if debugfs(after, todo, write=True)[1]:             # its words may have a name in them: they are not shown
        raise ValueError("debugfs is not content")
    if sp.run([tool("e2fsck"), "-fn", after], capture_output=True).returncode:
        raise ValueError("the file system is not clean afterwards")
    now = with_content(after, work / "now")
    if {p: now.get(p) for p in was} != was:
        raise ValueError("something that was there is another")
    want = {f: ["040700", uid, gid, ""] for f in folders}
    want |= {str(top / n): ["100600", uid, gid, str((source / n).stat().st_size), hashlib.sha256((source / n).read_bytes()).hexdigest()] for n in names}
    if {p: x for p, x in now.items() if p not in was} != want:
        raise ValueError("what is new is not just the files of the list")
    first = outside(disk, at, size)
    with after.open("rb") as f, disk.open("r+b") as o:
        o.seek(at)
        shutil.copyfileobj(f, o, CHUNK)
    if outside(disk, at, size) != first:
        raise ValueError("something outside the data partition is another")
    disk.rename(out)
    print(f"laid: {len(names)} files in {len(folders)} new folders of user {uid}; {len(was)} files and folders that were there are the same")
    print("the same outside the data partition, sha256", first)


def main(argv):
    os.umask(0o077)
    if argv[:1] == ["look"] and argv[1:]:
        return look(argv[1:])
    if argv[:1] != ["lay"] or len(argv) != 5:
        sys.exit(__doc__)
    if KEYLESS.exists() or os.environ.get("IVX_KEYLESS"):
        sys.exit("STOP: this machine holds no keys")
    listing, source, image, out = map(Path, argv[1:])
    out = out.parent.resolve() / out.name
    allowed = [Path(d).resolve() for d in os.environ.get("IVX_KEYED_DIRS", "").split(":") if d]
    if out.exists() or not any(out.is_relative_to(d) for d in allowed):
        sys.exit("STOP: OUT is there already, or in no folder of IVX_KEYED_DIRS")
    for old in out.parent.glob(".lay.*"):
        shutil.rmtree(old)
    with tempfile.TemporaryDirectory(prefix=".lay.", dir=out.parent) as work:
        lay(listing, source, image, out, Path(work))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as e:
        sys.exit(f"STOP: {e}")

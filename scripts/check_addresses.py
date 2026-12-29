#!/usr/bin/env python3
"""No TIPC address of IVX is used twice, and no model has one that manifests/addresses.yaml does not know.
What the packages in manifests/*.art declare is declared there only: another file of such a package equals the one there
byte for byte, or has only compositions and clusters (who runs the node is its own repository's to say).
No plugin asks who sits where (CabinSeating), nor from which seat somebody spoke (TurnSeat), nor for another profile
(ProfileSwitching): it reads which one is active.
Each plugin.yaml has the name and the id that the ledger gave out, and the hosts it names are host names, or
"*.NAME" for all under one. Beside it, in nina/, every tool and every verb begins with the prefix that the ledger gave the plugin.
ivx-hmi's plugins/template is left out: it has no name and no id until a plugin is made from it, and that one is read.

Each domain of the vehicle's signals has one owner, and the ledger names it, not the signals: a settable row of a table
(vehicle/link in ivx-hmi) stands in the owner's plugin, a token (*.scope) may `actuate` only paths of one owner's domains, each
path in one token, and where the ledger says `reads`, only the owner's repository has a token to read there. A plugin of another
repository is held to it by this same program, run over that repository. Who provides, the vehicle itself, is left out, and so
are tests and a token for all of `read`.

usage: check_addresses.py [ROOT ...]    each ROOT is a Git checkout or a directory with .art models and plugin.yaml
Exit 0: clean. 1: problems, one per line. 2: wrong usage.
"""
from pathlib import Path
import re
import subprocess as sp
import sys

import yaml

LEDGER = Path(__file__).resolve().parent.parent / "manifests/addresses.yaml"
SHARED = sorted(LEDGER.parent.glob("*.art"))
TEMPLATE = ("plugins", "template")
FIELDS = {"roles": {"type", "role", "instances", "state", "package", "for"}, "plugins": {"id", "name", "prefix", "package"},
          "nodes": {"type", "instance", "node"}, "retired": {"first", "last", "was"}, "vehicle": {"domain", "owner", "alone"}}
# Strings first, so that "//" inside one starts no comment.
TOKENS = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.S)
DECLARES = re.compile(r"^\s*(?:message|enum|interface|node)\b", re.M)
# A name of two parts or more, in lower case: no scheme, port, path or bare number; "*." only before it.
HOST = re.compile(r"(?=.{1,253}$)(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
PREFIX = re.compile(r"[a-z][a-z0-9]*")  # no underscore: where it ends is never in doubt
NOT_FOR_PLUGINS = re.compile(r"\brequires\s+(CabinSeating|TurnSeat|ProfileSwitching)\b")  # the first two are Nina's core's to ask, a switch is offered to nobody
PATH = re.compile(r"Vehicle(?:\.[A-Z][A-Za-z0-9]*)+")  # one signal, no wildcard
SETTABLE = re.compile(r'"(Vehicle[\w.]*)"\s*,\s*(?:\w+::)*Kind::\w+\s*,[^,{}]+,[^,{}]+,\s*true\b')
CODE = ("*.h", "*.hh", "*.cc", "*.cpp")
ADDRESS = re.compile(r"tipc\s+type\s*=\s*(\w+)\s+instance\s*=\s*(\w+)")


def within(path, domain):
    return path == domain or path.startswith(domain + ".")


class Ledger:
    def __init__(self, text):
        data = yaml.safe_load(text)
        self.problems = []
        if set(data) != {"prefix", *FIELDS}:
            raise ValueError(f"ledger: sections {sorted(data)}")
        for section, fields in FIELDS.items():
            for row in data[section]:
                if set(row) != fields:
                    raise ValueError(f"ledger: {section} row {row} must have {sorted(fields)}")
        self.prefix = data["prefix"]
        self.roles = {r["type"]: r for r in data["roles"]}
        self.plugins = {p["id"]: p for p in data["plugins"]}
        self.nodes = {(n["type"], n["instance"]): n["node"] for n in data["nodes"]}
        self.vehicle = data["vehicle"]
        self.retired = [(r["first"], r["last"]) for r in data["retired"]]
        self._check(data)

    def _check(self, data):
        def once(what, values):
            for value in sorted({v for v in values if values.count(v) > 1}):
                self.problems.append(f"ledger: {what} {value} is given twice")

        once("role", [r["role"] for r in data["roles"]])
        once("plugin id", [p["id"] for p in data["plugins"]])
        once("plugin name", [p["name"] for p in data["plugins"]])
        once("prefix", [p["prefix"] for p in data["plugins"] if p["prefix"]])
        once("package", [p["package"] for p in data["plugins"] if p["package"]])
        once("node", [n["node"] for n in data["nodes"]])
        writers = {r["role"] for r in data["roles"]} | {p["name"] for p in data["plugins"]}
        for row in data["vehicle"]:
            if not PATH.fullmatch(row["domain"]):
                self.problems.append(f"ledger: {row['domain']} is not the path of one domain")
            if row["alone"] == "provides":      # one path that a package of the system gives, as a sensor does; no plugin and no role
                if row["owner"] in writers or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)+", row["owner"]):
                    self.problems.append(f"ledger: {row['domain']} is provided by {row['owner']}, which is no package of the system")
            elif row["owner"] not in writers:
                self.problems.append(f"ledger: {row['domain']} belongs to {row['owner']}, which is no role and no plugin")
            if row["alone"] not in ("sets", "reads", "provides"):
                self.problems.append(f"ledger: {row['domain']}: alone is sets, reads or provides")
        for i, one in enumerate(data["vehicle"]):
            for two in data["vehicle"][i + 1:]:
                if one["alone"] == two["alone"] and (within(one["domain"], two["domain"]) or within(two["domain"], one["domain"])):
                    self.problems.append(f"ledger: {one['domain']} and {two['domain']}: one is in the other")
        ranges = [(r["type"], r["type"], r["role"]) for r in data["roles"]]
        # Rows of `nodes` may share a type when their instances differ.
        once("address", [f"{n['type']:#x}:{n['instance']}" for n in data["nodes"]])
        ranges += [(t, t, "nodes") for t in sorted({n["type"] for n in data["nodes"]})]
        ranges += [(r["first"], r["last"], "retired") for r in data["retired"]]
        ranges.sort()
        for first, last, what in ranges:
            if first > last or first >> 12 != self.prefix or last >> 12 != self.prefix:
                self.problems.append(f"ledger: {first:#x} to {last:#x} ({what}) is not a range under {self.prefix:#x}")
        for (_, last, one), (first, _, two) in zip(ranges, ranges[1:]):
            if first <= last:
                self.problems.append(f"ledger: {first:#x} is given twice ({one}, {two})")
        for row in data["plugins"]:
            if not isinstance(row["id"], int) or row["id"] < 1:
                self.problems.append(f"ledger: plugin {row['name']}: id {row['id']} (0 is never a plugin)")
            if row["prefix"] is not None and not PREFIX.fullmatch(str(row["prefix"])):
                self.problems.append(f"ledger: plugin {row['name']}: prefix {row['prefix']!r} is not lower case letters and digits")
        for row in data["roles"]:
            if row["instances"] not in ("zero", "plugin", "core") or row["state"] not in ("given", "reserved"):
                self.problems.append(f"ledger: role {row['role']}: instances or state is not one of the known words")

    def owner(self, signal, alone):
        """Whose the signal is, or None."""
        return next((v["owner"] for v in self.vehicle if v["alone"] == alone and signal != v["domain"] and within(signal, v["domain"])), None)

    def refuses(self, kind, instance, node):
        """Why this node may not have this address, or None."""
        if (kind, instance) in self.nodes:
            owner = self.nodes[kind, instance]
            return None if owner == node else f"belongs to {owner}"
        if any(first <= kind <= last for first, last in self.retired):
            return "is retired"
        role = self.roles.get(kind)
        if role is None:
            return "is not in the ledger"
        if role["state"] == "reserved":
            return f"is reserved for {role['role']}"
        if instance == 0 and role["instances"] in ("zero", "core"):
            if role["package"] not in (None, node.rpartition(".")[0]):
                return f"is {role['role']}'s, package {role['package']}"
            return None
        if role["instances"] == "zero":
            return f"has role {role['role']}, whose only instance is 0"
        plugin = self.plugins.get(instance)
        if plugin is None:
            return f"has instance {instance}, which is no plugin's id"
        if plugin["package"] is None:
            return f"is plugin {plugin['name']}'s, whose package the ledger does not name yet"
        if node.rpartition(".")[0] != plugin["package"]:
            return f"is plugin {plugin['name']}'s, package {plugin['package']}"
        return None


def sources(root, pattern):
    """The files of a checkout with such a name, new ones included and ignored ones not; of a plain directory, all."""
    if (root / ".git").exists():
        names = sp.check_output(["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard",
                                 "--", f":(glob)**/{pattern}"], text=True)
        found = {root / n for n in names.split("\0") if n}
    else:
        found = root.rglob(pattern)
    return sorted(p for p in found if p.is_file() and p.relative_to(root).parts[:2] != TEMPLATE)


def bare(text):
    """The model without its comments and without what its strings say."""
    return TOKENS.sub(lambda m: '""' if m[0].startswith('"') else " ", text)


def package_of(text):
    """The package a model declares, or None."""
    match = re.search(r"\bpackage\s+([\w.]+)", bare(text))
    return match and match[1]


def addresses(text):
    """(type, instance, package.Node) for each address; ValueError where one cannot be read."""
    package, text = package_of(text), bare(text)
    found = []
    for at in re.finditer(r"\btipc\b", text):
        match = ADDRESS.match(text, at.start())
        nodes = re.findall(r"\bnode\s+(?:atomic\s+)?(\w+)", text[:at.start()])
        try:
            if package is None:
                raise ValueError("no package")
            kind, instance = int(match[1], 0), int(match[2], 0)
            found.append((kind, instance, f"{package}.{nodes[-1]}"))
        except (TypeError, IndexError, ValueError):
            line = text.count("\n", 0, at.start()) + 1
            raise ValueError(f"the address near line {line} cannot be read") from None
    return found


def check(ledger, roots):
    """(problems, number of models, number of addresses)."""
    problems, owners, files, count = list(ledger.problems), {}, 0, 0
    shared = {package_of(source.read_text()): source for source in SHARED}
    for root in roots:
        for path in sources(root, "*.art"):
            files += 1
            text = path.read_text()
            package = package_of(text)
            if package in shared and DECLARES.search(bare(text)) and path.read_bytes() != shared[package].read_bytes():
                problems.append(f"{path}: declares {package} and is not {shared[package].name} of ivx, byte for byte")
            if match := NOT_FOR_PLUGINS.search(bare(text)):
                if package in {row["package"] for row in ledger.plugins.values()}:
                    problems.append(f"{path}: {package} is a plugin's and may not ask {match[1]}")
            try:
                found = addresses(text)
            except ValueError as error:
                problems.append(f"{path}: {error}")
                continue
            here = set()
            for kind, instance, node in found:
                count += 1
                where = f"{path}: {node}: {kind:#x} instance {instance}"
                # The same node in two files is one node in two versions or copies; in one file it is a mistake.
                other = owners.setdefault((kind, instance), (node, path))
                if other[0] != node or (kind, instance) in here:
                    problems.append(f"{where} is used twice, also by {other[0]} in {other[1]}")
                here.add((kind, instance))
                if reason := ledger.refuses(kind, instance, node):
                    problems.append(f"{where} {reason}")
    return problems, files, count


def manifest(ledger, text):
    """What is wrong with one plugin.yaml, as far as the ledger and the form of `hosts` go."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        return [f"cannot be read: {' '.join(str(error).split())}"]
    if not isinstance(data, dict):
        return ["is not a table of fields"]
    problems, name, number = [], data.get("name"), data.get("id")
    given = {row["name"]: row["id"] for row in ledger.plugins.values()}
    if number is None:  # a plugin without a node of its own needs no id
        if name in given:
            problems.append(f"{name} has no id; the ledger gave it {given[name]}")
    elif type(number) is not int or number not in ledger.plugins:
        problems.append(f"id {number!r} is no plugin's in the ledger")
    elif ledger.plugins[number]["name"] != name:
        problems.append(f"id {number} belongs to {ledger.plugins[number]['name']}, not to {name}")
    hosts = data.get("hosts", [])
    if not isinstance(hosts, list):
        return problems + ["hosts is not a list"]
    problems += [f"hosts: {host!r} is not a host name" for host in hosts
                 if not isinstance(host, str) or not HOST.fullmatch(host)]
    problems += [f"hosts: {host!r} is there twice" for i, host in enumerate(hosts) if host in hosts[:i]]
    return problems


def offered(folder):
    """(file, name) of each tool and verb in a plugin's nina/ folder; ValueError where a file cannot be read."""
    found = []
    for name, pick in (("tools.yaml", lambda d: [t["name"] for t in d["tools"]]),
                       ("rules/intent.yaml", lambda d: [v["verb"] for v in d["verbs"]]),
                       ("rules/host.yaml", lambda d: [d["readings"]["tool"]] if "readings" in d else [])):
        if (folder / name).is_file():
            try:
                found += [(name, str(word)) for word in pick(yaml.safe_load((folder / name).read_text()))]
            except (yaml.YAMLError, KeyError, TypeError) as error:
                raise ValueError(f"nina/{name} cannot be read: {' '.join(str(error).split())}") from None
    if (folder / "rules/port.llp").is_file():
        text = re.sub(r"%[^\n]*", "", (folder / "rules/port.llp").read_text())
        for names in re.findall(r"<\s*offered\s*\{([^}]*)\}", text):
            found += [("rules/port.llp", word) for word in re.split(r"[\s,]+", names) if word]
    return found


def names(ledger, path):
    """What is wrong with the names in nina/ beside this plugin.yaml."""
    try:
        found = offered(path.parent / "nina")
        row = ledger.plugins.get((yaml.safe_load(path.read_text()) or {}).get("id"))
    except ValueError as error:
        return [str(error)]
    except (yaml.YAMLError, AttributeError, TypeError):
        return []  # manifest() says so
    if not found or row is None:
        return []
    if row["prefix"] is None:
        return [f"has tools for Nina, and the ledger gave {row['name']} no prefix"]
    # The verbs of intent.yaml are written in capitals.
    return [f"nina/{file}: {name} does not begin with {row['prefix']}_" for file, name in found
            if not re.fullmatch(row["prefix"] + "_[a-z0-9_]+", name.lower())]


def check_manifests(ledger, roots):
    """(problems, number of plugin.yaml)."""
    paths = [path for root in roots for path in sources(root, "plugin.yaml")]
    return [f"{path}: {problem}" for path in paths 
            for problem in manifest(ledger, path.read_text()) + names(ledger, path)], len(paths)


def check_vehicle(ledger, roots):
    """(problems, number of settable rows and grants)."""
    problems, tokens, count = [], {}, 0
    for root in roots:
        plugins = {}
        for path in sources(root, "plugin.yaml"):
            name = yaml.safe_load(path.read_text())
            plugins[path.parent] = name.get("name") if isinstance(name, dict) else None
        seen = set()
        for path in sorted({p for pattern in CODE for p in sources(root, pattern)}):
            if path.stem.endswith("_test"):
                continue
            for signal in SETTABLE.findall(path.read_text(errors="replace")):
                count += 1
                owner = ledger.owner(signal, "sets")
                seen.add(owner)
                # The plugin whose folder it is in; code beside the plugins of a repository is any of theirs.
                here = [plugins[p] for p in path.parents if p in plugins][:1] or (list(plugins.values()) if not (root / "vehicle/link").is_dir() else [])
                if owner is None:
                    problems.append(f"{path}: {signal} may be set, and the ledger names nobody who sets it")
                elif owner not in here:
                    problems.append(f"{path}: {signal} is set by {owner} alone, in its own plugin")
        # Not seen is no clean result: the row may be written in a way that SETTABLE cannot read. (Before the library: no such rows.)
        if (root / "vehicle/link/Readings.h").is_file():
            problems += [f"{root}: no row of {name} sets anything, and the ledger gives it a domain" for name in sorted(filter(None, plugins.values()))
                         if name not in seen and any(v["owner"] == name and v["alone"] == "sets" for v in ledger.vehicle)]
        for path in sources(root, "*.scope"):
            grants = [word for line in path.read_text().splitlines() if not line.startswith("#") for word in line.split()]
            given = [g.partition(":")[2] for g in grants if g.startswith("provide:")]
            for signal in given:
                count += 1
                if not any(v["alone"] == "provides" and v["domain"] == signal for v in ledger.vehicle):
                    problems.append(f"{path}: may provide {signal}, which the ledger gives to nobody")
                elif signal in tokens:
                    problems.append(f"{path}: {signal} may be provided with {tokens[signal].name} already")
                tokens.setdefault(signal, path)
            if given and any(g == "provide" or g.startswith("actuate") for g in grants):
                problems.append(f"{path}: who provides one path provides nothing else and sets nothing")
            if any(re.split(":", g)[0] == "provide" for g in grants):
                continue
            owners = set()
            for grant in grants:
                what, _, signal = grant.partition(":")
                if what == "read" and signal:
                    alone = next((v["owner"] for v in ledger.vehicle if v["alone"] == "reads" and (within(signal.rstrip(".*"), v["domain"]) or within(v["domain"], signal.rstrip(".*")))), None)
                    if alone and alone not in plugins.values():
                        problems.append(f"{path}: may read {signal}, which {alone} alone reads")
                if what != "actuate":
                    continue
                count += 1
                owner = ledger.owner(signal, "sets") if PATH.fullmatch(signal) else None
                if owner is None:
                    problems.append(f"{path}: may set {signal or 'everything'}, which the ledger gives to nobody")
                    continue
                owners.add(owner)
                other = next((p for s, p in tokens.items() if p != path and (within(s, signal) or within(signal, s))), None)
                if other:
                    problems.append(f"{path}: {signal} may be set with {other.name} already")
                tokens.setdefault(signal, path)
            if len(owners) > 1:
                problems.append(f"{path}: one token for the domains of {' and '.join(sorted(owners))}")
    return problems, count


def main(arguments):
    roots = [Path(a) for a in arguments] or [LEDGER.parent.parent]
    if any(a.startswith("-") for a in arguments) or not all(r.is_dir() for r in roots):
        print(__doc__, file=sys.stderr)
        return 2
    ledger = Ledger(LEDGER.read_text())
    problems, files, count = check(ledger, roots)
    wrong, manifests = check_manifests(ledger, roots)
    problems += wrong
    wrong, settable = check_vehicle(ledger, roots)
    problems += wrong
    for problem in problems:
        print(problem)
    print(f"addresses: {len(problems)} problems, {count} addresses in {files} models, {manifests} plugin.yaml, {settable} settable rows and grants")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

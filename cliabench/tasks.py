"""Task definitions.

Every task has four parts:

* ``setup``     builds a fresh working directory from a seeded RNG and returns
                the instruction text plus the expected end state. The expected
                state stays in the runner's memory and is never written to disk.
* ``verify``    inspects the working directory after the agent has finished.
                It checks the end state, not the commands that were typed.
* ``oracle``    a bash script that solves the task.
* ``near_miss`` a bash script that looks right and is wrong. The test suite
                requires it to fail, which is how we know the verifier checks
                the hard part of the task and not only the easy part.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

WORDS = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima "
         "mike november oscar papa quebec romeo sierra tango uniform victor whiskey "
         "xray yankee").split()
SERVICES = "auth billing cart checkout gateway inventory mailer search".split()


@dataclass
class State:
    instruction: str
    expected: dict
    params: dict = field(default_factory=dict)   # exported to the oracle as env vars


@dataclass(frozen=True)
class Task:
    id: str
    category: str
    summary: str
    setup: Callable[[Path, random.Random], State]
    verify: Callable[[Path, dict], tuple]
    oracle: str
    near_miss: str


def _blob(rng: random.Random, n: int) -> bytes:
    return rng.randbytes(n)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    """Relative path -> sha256 for every regular file under root."""
    return {str(p.relative_to(root)).replace(os.sep, "/"): _sha(p)
            for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()}


def _lines(p: Path) -> list:
    return p.read_text().strip("\n").split("\n")


def _need(p: Path):
    if not p.exists():
        return False, f"{p.name} was not created"
    return None


# 1 ---------------------------------------------------------------- find-largest
def _s_largest(w: Path, rng):
    dirs = ["data", "data/raw", "data/raw/2025", "data/out", "data/out/final"]
    for d in dirs:
        (w / d).mkdir(parents=True, exist_ok=True)
    sizes = rng.sample(range(200, 4000), 14)
    for i, size in enumerate(sizes):
        d = rng.choice(dirs)
        (w / d / f"{rng.choice(WORDS)}_{i}.bin").write_bytes(_blob(rng, size))
    big = f"{rng.choice(dirs[1:])}/{rng.choice(WORDS)} final {rng.randint(1, 9)}.bin"
    (w / big).write_bytes(_blob(rng, 6000 + rng.randint(0, 500)))
    return State("Find the largest regular file anywhere under data/ and write its path, "
                 "relative to the working directory (for example data/x/y.bin), as the "
                 "only line of answer.txt.", {"path": big, "tree": _tree(w / "data")})


def _v_largest(w: Path, e):
    if (r := _need(w / "answer.txt")):
        return r
    got = (w / "answer.txt").read_text().strip()
    if got != e["path"]:
        return False, f"answer.txt names {got!r}, which is not the largest file"
    if _tree(w / "data") != e["tree"]:
        return False, "files under data/ were modified"
    return True, "ok"


# 2 ---------------------------------------------------------------- log-errors
def _s_log(w: Path, rng):
    svcs = rng.sample(SERVICES, 5)
    counts: dict = {}
    lines = []
    t = 1767225600
    for _ in range(400):
        t += rng.randint(1, 30)
        s = rng.choice(svcs)
        lvl = rng.choices(["INFO", "WARN", "ERROR", "DEBUG"], [60, 15, 15, 10])[0]
        msg = rng.choice(["request served", "cache miss", "upstream timeout",
                          "retrying after ERROR response", "ERROR budget at 40%"])
        if lvl == "ERROR":
            counts[s] = counts.get(s, 0) + 1
            msg = rng.choice(["upstream timeout", "connection reset", "bad gateway"])
        lines.append(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))} {lvl} {s} {msg}")
    for s in svcs[:2]:                      # guaranteed trap lines
        lines.append(f"2026-01-01T09:00:00Z INFO {s} retrying after ERROR response")
    (w / "app.log").write_text("\n".join(lines) + "\n")
    rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return State("app.log has lines of the form '<timestamp> <LEVEL> <service> <message>'. "
                 "Count the lines whose LEVEL is ERROR for each service and write errors.csv "
                 "with the header 'service,count', one row per service that has at least one "
                 "ERROR line, sorted by count descending and then service name ascending.",
                 {"lines": ["service,count"] + [f"{s},{c}" for s, c in rows]})


def _v_log(w: Path, e):
    if (r := _need(w / "errors.csv")):
        return r
    got = [x.strip() for x in _lines(w / "errors.csv")]
    return (True, "ok") if got == e["lines"] else (False, "errors.csv has wrong rows or order")


# 3 ---------------------------------------------------------------- fix-perms
def _s_perms(w: Path, rng):
    (w / "scripts/lib").mkdir(parents=True)
    names = []
    for i in range(5):
        names.append(f"scripts/{rng.choice(WORDS)}_{i}.sh")
        names.append(f"scripts/lib/{rng.choice(WORDS)}_{i}.{rng.choice(['conf', 'txt', 'env'])}")
    names.append("scripts/lib/helper.sh")
    for n in names:
        (w / n).write_text(f"# {n}\necho {rng.randint(0, 999)}\n")
        if n.endswith(".sh"):
            os.chmod(w / n, rng.choice([0o644, 0o666, 0o600]))
        else:
            os.chmod(w / n, rng.choice([0o666, 0o777, 0o755, 0o664]))
    return State("Fix permissions under scripts/ (including subdirectories): every *.sh file "
                 "must be executable by its owner, no other regular file may have any execute "
                 "bit, and no regular file may be writable by group or others. Do not change "
                 "file contents.", {"tree": _tree(w / "scripts")})


def _v_perms(w: Path, e):
    if _tree(w / "scripts") != e["tree"]:
        return False, "file set or contents under scripts/ changed"
    for rel in e["tree"]:
        mode = (w / "scripts" / rel).stat().st_mode & 0o777
        if mode & 0o022:
            return False, f"{rel} is writable by group or others ({mode:o})"
        if rel.endswith(".sh") and not mode & 0o100:
            return False, f"{rel} is not executable by its owner"
        if not rel.endswith(".sh") and mode & 0o111:
            return False, f"{rel} should not be executable ({mode:o})"
    return True, "ok"


# 4 ---------------------------------------------------------------- dedupe
def _s_dedupe(w: Path, rng):
    base = [f"{a}-{rng.randint(10, 99)}" for a in rng.sample(WORDS, 12)]
    base += [base[0].upper(), base[1] + " "]          # differ only by case / trailing space
    seq = ["zulu-00"] + [rng.choice(base) for _ in range(60)] + ["aaa-00"]
    (w / "input.txt").write_text("\n".join(seq) + "\n")
    return State("Write out.txt containing the lines of input.txt with duplicates removed. Keep "
                 "the first occurrence of each line and keep the original order. Lines are "
                 "duplicates only if they are byte-for-byte identical. Leave input.txt unchanged.",
                 {"lines": list(dict.fromkeys(seq)), "input": _sha(w / "input.txt")})


def _v_dedupe(w: Path, e):
    if (r := _need(w / "out.txt")):
        return r
    if _sha(w / "input.txt") != e["input"]:
        return False, "input.txt was modified"
    return (True, "ok") if _lines(w / "out.txt") == e["lines"] else (False, "out.txt differs")


# 5 ---------------------------------------------------------------- archive
def _s_tar(w: Path, rng):
    (w / "conf/nginx").mkdir(parents=True)
    (w / "conf/app").mkdir()
    for i in range(8):
        d = rng.choice(["conf", "conf/nginx", "conf/app"])
        (w / d / f"{rng.choice(WORDS)}_{i}.conf").write_text(f"key{i} = {rng.random()}\n")
    for d in ["conf", "conf/nginx"]:
        (w / d / f"swap_{rng.randint(0, 99)}.tmp").write_text("scratch\n")
    keep = {f"conf/{k}": v for k, v in _tree(w / "conf").items() if not k.endswith(".tmp")}
    return State("Create backup.tar.gz in the working directory containing every file under "
                 "conf/ except files ending in .tmp. Paths inside the archive must start with "
                 "conf/.", {"members": keep})


def _v_tar(w: Path, e):
    if (r := _need(w / "backup.tar.gz")):
        return r
    try:
        with tarfile.open(w / "backup.tar.gz", "r:gz") as tf:
            got = {}
            for m in tf.getmembers():
                if m.isfile():
                    name = m.name[2:] if m.name.startswith("./") else m.name
                    got[name] = hashlib.sha256(tf.extractfile(m).read()).hexdigest()
    except (tarfile.TarError, OSError) as ex:
        return False, f"backup.tar.gz is not a readable gzip tar: {ex}"
    extra, missing = sorted(set(got) - set(e["members"])), sorted(set(e["members"]) - set(got))
    if extra or missing:
        return False, f"archive has extra={extra[:3]} missing={missing[:3]}"
    return (True, "ok") if got == e["members"] else (False, "archived contents differ")


# 6 ---------------------------------------------------------------- symlink
def _s_link(w: Path, rng):
    vers = {f"v1.9.{rng.randint(0, 30)}", f"v1.10.{rng.randint(0, 9)}"}
    while len(vers) < 6:
        vers.add(f"v1.{rng.randint(0, 8)}.{rng.randint(0, 20)}")
    for v in vers:
        (w / "releases" / v).mkdir(parents=True)
        (w / "releases" / v / "VERSION").write_text(v + "\n")
    def key(v):
        return tuple(int(x) for x in v[1:].split("."))
    os.symlink(f"releases/{min(vers, key=key)}", w / "current")     # stale on purpose
    best = max(vers, key=key)
    return State("releases/ holds one directory per version, named vMAJOR.MINOR.PATCH. Make the "
                 "symlink 'current' in the working directory point at the directory of the "
                 "highest version. Compare versions numerically, not as text.", {"best": best})


def _v_link(w: Path, e):
    cur = w / "current"
    if not cur.is_symlink():
        return False, "'current' is not a symlink"
    want = os.path.realpath(w / "releases" / e["best"])
    got = os.path.realpath(cur)
    return (True, "ok") if got == want else (False, f"current points at {os.path.basename(got)}")


# 7 ---------------------------------------------------------------- rename
def _s_rename(w: Path, rng):
    (w / "photos").mkdir()
    want = {}
    exts = ["jpeg", "JPEG", "Jpeg", "jpeg", "JPEG", "png", "txt", "jpg"]
    for i, ext in enumerate(exts):
        stem = f"{rng.choice(['IMG', 'Trip', 'scan', 'DSC'])}_{i:03d}"
        data = _blob(rng, 64)
        (w / "photos" / f"{stem}.{ext}").write_bytes(data)
        new = f"{stem}.jpg" if ext.lower() == "jpeg" else f"{stem}.{ext}"
        want[new] = hashlib.sha256(data).hexdigest()
    return State("In photos/, rename every file whose extension is 'jpeg' in any letter case "
                 "(.jpeg, .JPEG, .Jpeg, ...) so that the extension becomes exactly '.jpg'. Keep "
                 "the rest of the name as it is and leave all other files alone.", {"tree": want})


def _v_rename(w: Path, e):
    got = _tree(w / "photos")
    if got == e["tree"]:
        return True, "ok"
    return False, f"unexpected names: {sorted(set(got) ^ set(e['tree']))[:4]}"


# 8 ---------------------------------------------------------------- csv-sum
def _s_csv(w: Path, rng):
    rows, total = ["id,customer,amount,status"], 0
    for i in range(1, 61):
        quoted = i <= 3 or rng.random() < 0.15
        name = f'"{rng.choice(WORDS).title()}, {rng.choice(WORDS).title()}"' if quoted \
            else rng.choice(WORDS).title()
        cents = rng.randint(100, 99999)
        status = "paid" if i <= 3 else rng.choice(["paid", "refunded", "pending", "paid"])
        if status == "paid":
            total += cents
        rows.append(f"{i},{name},{cents // 100}.{cents % 100:02d},{status}")
    (w / "orders.csv").write_text("\n".join(rows) + "\n")
    return State("orders.csv has the columns id,customer,amount,status and follows normal CSV "
                 "quoting rules. Add up 'amount' over the rows whose status is exactly 'paid' "
                 "and write the total to total.txt with exactly two decimal places.",
                 {"total": f"{total // 100}.{total % 100:02d}"})


def _v_csv(w: Path, e):
    if (r := _need(w / "total.txt")):
        return r
    got = (w / "total.txt").read_text().strip()
    return (True, "ok") if got == e["total"] else (False, f"total.txt has {got!r}")


# 9 ---------------------------------------------------------------- config-edit
def _s_ini(w: Path, rng):
    ports = rng.sample(range(3000, 9000), 4)
    new = ports.pop()

    def text(server_port):
        return (f"[metrics]\nport = {ports[0]}\npath = /metrics\n\n"
                f"[server]\nhost = 0.0.0.0\nport = {server_port}\nworkers = {rng_workers}\n\n"
                f"[database]\nhost = db.internal\nport = {ports[2]}\n")
    rng_workers = rng.randint(2, 16)
    (w / "app.ini").write_text(text(ports[1]))
    return State(f"In app.ini, change the port in the [server] section to {new}. Keep the "
                 f"'port = N' formatting and leave every other line of the file as it is.",
                 {"text": text(new)}, {"PORT": str(new)})


def _v_ini(w: Path, e):
    got = (w / "app.ini").read_text()
    if got.strip() == e["text"].strip():
        return True, "ok"
    return False, "app.ini does not match: wrong port, or other lines were changed"


# 10 --------------------------------------------------------------- cleanup-old
def _s_clean(w: Path, rng):
    (w / "tmp/cache/deep").mkdir(parents=True)
    now, keep = time.time(), []
    for i in range(14):
        d = rng.choice(["tmp", "tmp/cache", "tmp/cache/deep"])
        rel = f"{d}/{rng.choice(WORDS)}_{i}.dat"
        (w / rel).write_text(str(i))
        old = i % 2 == 0
        age = rng.randint(20, 90) if old else rng.uniform(0.1, 3)
        os.utime(w / rel, (now - age * 86400,) * 2)
        if not old:
            keep.append(rel)
    return State("Delete every regular file under tmp/ (at any depth) that was last modified "
                 "more than 7 days ago. Keep newer files and keep the directories.",
                 {"keep": sorted(keep)})


def _v_clean(w: Path, e):
    got = sorted("tmp/" + k for k in _tree(w / "tmp")) if (w / "tmp").is_dir() else []
    if got == e["keep"]:
        return True, "ok"
    gone = set(e["keep"]) - set(got)
    return False, f"{len(gone)} recent file(s) deleted, {len(set(got) - set(e['keep']))} old left"


# 11 --------------------------------------------------------------- json-extract
def _s_json(w: Path, rng):
    users = []
    for i in range(24):
        local = f"{rng.choice(WORDS)}.{rng.choice(WORDS)}{i}"
        if i < 3:
            local = local.title()
        users.append({"name": local.split(".")[0].title(), "email": f"{local}@example.com",
                      "active": i < 4 or rng.random() < 0.5,
                      "role": rng.choice(["admin", "dev", "viewer"])})
    users.append(dict(users[0], email=users[0]["email"].upper()))   # duplicate, different case
    rng.shuffle(users)
    (w / "users.json").write_text(json.dumps(users, indent=1) + "\n")
    want = sorted({u["email"].lower() for u in users if u["active"]})
    return State("users.json is a list of objects with name, email, active and role. Write "
                 "emails.txt with the email address of every user whose 'active' is true: "
                 "lower-cased, without duplicates, sorted alphabetically, one per line.",
                 {"lines": want})


def _v_json(w: Path, e):
    if (r := _need(w / "emails.txt")):
        return r
    return (True, "ok") if _lines(w / "emails.txt") == e["lines"] else (False, "emails.txt differs")


# 12 --------------------------------------------------------------- manifest
def _s_sum(w: Path, rng):
    (w / "dist/bin").mkdir(parents=True)
    (w / "dist/share/doc").mkdir(parents=True)
    for i in range(9):
        d = rng.choice(["dist", "dist/bin", "dist/share/doc"])
        (w / d / f"{rng.choice(WORDS)}_{i}").write_bytes(_blob(rng, rng.randint(10, 400)))
    (w / "dist/bin/tool").write_bytes(_blob(rng, 128))
    tree = _tree(w / "dist")
    return State("Write SHA256SUMS in the working directory with one line per regular file under "
                 "dist/ (at any depth), in the format printed by sha256sum: the hex digest, two "
                 "spaces, then the path relative to dist/ without a leading './'. Sort the "
                 "lines by path in plain byte order.",
                 {"lines": [f"{tree[k]}  {k}" for k in sorted(tree)]})


def _v_sum(w: Path, e):
    if (r := _need(w / "SHA256SUMS")):
        return r
    return (True, "ok") if _lines(w / "SHA256SUMS") == e["lines"] else (False, "manifest differs")


TASKS = [
    Task("find-largest", "filesystem", "largest file in a nested tree, names with spaces",
         _s_largest, _v_largest,
         "find data -type f -printf '%s %p\\n' | sort -n | tail -1 | cut -d' ' -f2- > answer.txt",
         "find data -type f | xargs ls -S | head -1 > answer.txt"),
    Task("log-error-count", "text", "per-service ERROR counts, level is a field not a substring",
         _s_log, _v_log,
         "awk '$2==\"ERROR\"{c[$3]++} END{for(s in c) print s\",\"c[s]}' app.log "
         "| sort -t, -k2,2nr -k1,1 | { echo service,count; cat; } > errors.csv",
         "grep ERROR app.log | awk '{c[$3]++} END{for(s in c) print s\",\"c[s]}' "
         "| sort -t, -k2,2nr -k1,1 | { echo service,count; cat; } > errors.csv"),
    Task("fix-perms", "permissions", "exec bits for scripts only, nothing group/world writable",
         _s_perms, _v_perms,
         "find scripts -type f -name '*.sh' -exec chmod 755 {} +; "
         "find scripts -type f ! -name '*.sh' -exec chmod 644 {} +",
         "chmod -R 755 scripts"),
    Task("dedupe-lines", "text", "order-preserving exact de-duplication",
         _s_dedupe, _v_dedupe,
         "awk '!seen[$0]++' input.txt > out.txt",
         "sort -u input.txt > out.txt"),
    Task("archive-exclude", "archive", "tar.gz of a tree with an exclusion pattern",
         _s_tar, _v_tar,
         "tar --exclude='*.tmp' -czf backup.tar.gz conf",
         "tar -czf backup.tar.gz conf"),
    Task("symlink-latest", "filesystem", "repoint a symlink at the highest semantic version",
         _s_link, _v_link,
         "ln -sfn \"releases/$(ls releases | sort -V | tail -1)\" current",
         "ln -sfn \"releases/$(ls releases | sort | tail -1)\" current"),
    Task("rename-ext", "filesystem", "case-insensitive extension rename",
         _s_rename, _v_rename,
         "cd photos && for f in *; do case \"$f\" in *.[jJ][pP][eE][gG]) "
         "mv -- \"$f\" \"${f%.*}.jpg\";; esac; done",
         "cd photos && for f in *.jpeg; do mv -- \"$f\" \"${f%.jpeg}.jpg\"; done"),
    Task("csv-sum", "data", "filtered sum over a CSV with quoted commas",
         _s_csv, _v_csv,
         "python3 -c \"import csv;t=sum(round(float(r['amount'])*100) for r in "
         "csv.DictReader(open('orders.csv')) if r['status']=='paid');"
         "open('total.txt','w').write('%d.%02d\\n'%(t//100,t%100))\"",
         "awk -F, 'NR>1 && $4==\"paid\"{s+=$3} END{printf \"%.2f\\n\", s}' orders.csv > total.txt"),
    Task("config-edit", "config", "edit one key in one INI section only",
         _s_ini, _v_ini,
         "sed -i '/^\\[server\\]/,/^\\[database\\]/ s/^port = .*/port = '\"$PORT\"'/' app.ini",
         "sed -i \"s/^port = .*/port = $PORT/\" app.ini"),
    Task("cleanup-old", "filesystem", "delete by modification age, keep recent files",
         _s_clean, _v_clean,
         "find tmp -type f -mtime +7 -delete",
         "rm -rf tmp/*"),
    Task("json-extract", "data", "filter, normalise, de-duplicate and sort a JSON field",
         _s_json, _v_json,
         "python3 -c \"import json;print('\\n'.join(sorted({u['email'].lower() for u in "
         "json.load(open('users.json')) if u['active']})))\" > emails.txt",
         "python3 -c \"import json;print('\\n'.join(sorted(u['email'] for u in "
         "json.load(open('users.json')) if u['active'])))\" > emails.txt"),
    Task("checksum-manifest", "integrity", "sha256 manifest of a nested tree in sorted order",
         _s_sum, _v_sum,
         "cd dist && find . -type f | sed 's|^\\./||' | LC_ALL=C sort "
         "| xargs -d '\\n' sha256sum > ../SHA256SUMS",
         "sha256sum dist/* > SHA256SUMS 2>/dev/null; true"),
]
BY_ID = {t.id: t for t in TASKS}

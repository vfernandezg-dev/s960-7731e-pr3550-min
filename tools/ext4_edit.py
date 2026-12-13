#!/usr/bin/env python3
"""Rootless editing of Android ext4 images through debugfs.

Preserves mode, uid/gid and extended attributes (security.selinux, security.capability)
when replacing files, and supports recursive delete. Used as a module from build.py.
"""
import os
import re
import subprocess
import tempfile

ENV = dict(os.environ, DEBUGFS_PAGER="__none__", PAGER="cat", LC_ALL="C")
TYPE_BITS = {"regular": 0o100000, "directory": 0o040000, "symlink": 0o120000}
OK_OUTPUT = re.compile(r"^(Allocated inode: \d+|)$")


class Ext4Error(RuntimeError):
    pass


def q(path):
    if '"' in path or "\n" in path:
        raise Ext4Error(f"unsupported path: {path!r}")
    return f'"{path}"'


class Image:
    def __init__(self, path):
        self.path = path
        self.log = []          # (command, output) of each write operation

    # ---- execution -------------------------------------------------------
    def run(self, cmds, write=False):
        """Run commands in a single debugfs session. Returns [(cmd, output)]."""
        if not cmds:
            return []
        with tempfile.NamedTemporaryFile("w", suffix=".dbg", delete=False) as f:
            f.write("\n".join(cmds) + "\n")
            script = f.name
        try:
            args = ["debugfs"] + (["-w"] if write else []) + ["-f", script, self.path]
            p = subprocess.run(args, env=ENV, capture_output=True)
        finally:
            os.unlink(script)
        text = p.stdout.decode("utf-8", "replace") + "\n" + "\n".join(
            l for l in p.stderr.decode("utf-8", "replace").splitlines() if not l.startswith("debugfs 1."))
        results, cur = [], None
        for line in text.splitlines():
            if line.startswith("debugfs: "):
                cur = [line[len("debugfs: "):], []]
                results.append(cur)
            elif cur is not None:
                cur[1].append(line)
            elif line.strip():
                raise Ext4Error(f"debugfs: {line}")
        if len(results) != len(cmds):
            raise Ext4Error(f"debugfs returned {len(results)} replies for {len(cmds)} commands:\n{text[-2000:]}")
        out = [(c, "\n".join(o).strip()) for c, o in results]
        if write:
            self.log.extend(out)
            bad = [(c, o) for c, o in out if not all(OK_OUTPUT.match(l.strip()) for l in o.splitlines())]
            if bad:
                raise Ext4Error("debugfs errors:\n" + "\n".join(f"  {c}\n    {o}" for c, o in bad[:20]))
        return out

    # ---- reading ---------------------------------------------------------
    def stat_many(self, paths):
        """{path: None | dict(type, perm, uid, gid, size, ino)}"""
        res = {}
        for (cmd, out), path in zip(self.run([f"stat {q(p)}" for p in paths]), paths):
            m = re.search(r"Inode:\s*(\d+)\s+Type:\s*(\w+)\s+Mode:\s*(\d+)", out)
            if not m:
                res[path] = None
                continue
            u = re.search(r"User:\s*(\d+)\s+Group:\s*(\d+)", out)
            s = re.search(r"Size:\s*(\d+)", out)
            res[path] = dict(ino=int(m.group(1)), type=m.group(2), perm=int(m.group(3), 8),
                             uid=int(u.group(1)), gid=int(u.group(2)), size=int(s.group(1)) if s else 0)
        return res

    def stat(self, path):
        return self.stat_many([path])[path]

    def exists(self, path):
        return self.stat(path) is not None

    def ls_many(self, dirs):
        """{dir: [(name, octal_type, ino)]} without '.' or '..'"""
        res = {}
        for (cmd, out), d in zip(self.run([f"ls -p {q(d)}" for d in dirs]), dirs):
            ents = []
            for line in out.splitlines():
                parts = line.split("/")
                if len(parts) >= 7 and parts[1].isdigit():
                    name = parts[5]
                    if name not in (".", ".."):
                        ents.append((name, int(parts[2], 8), int(parts[1])))
            res[d] = ents
        return res

    def tree(self, top):
        """Return (files, directories) under top; directories ordered deepest first."""
        st = self.stat(top)
        if st is None:
            return None
        if st["type"] != "directory":
            return [top], []
        files, dirs, level = [], [top], [top]
        while level:
            nxt = []
            for d, ents in self.ls_many(level).items():
                for name, mode, _ in ents:
                    p = d.rstrip("/") + "/" + name
                    if mode & 0o170000 == 0o040000:
                        dirs.append(p)
                        nxt.append(p)
                    else:
                        files.append(p)
            level = nxt
        return files, sorted(dirs, key=lambda p: -p.count("/"))

    def read(self, path):
        p = subprocess.run(["debugfs", "-R", f"cat {q(path)}", self.path], env=ENV, capture_output=True)
        if b"File not found" in p.stderr:
            raise Ext4Error(f"does not exist: {path}")
        return p.stdout

    def xattrs(self, path, tmpdir):
        """{name: bytes} of the file's extended attributes."""
        (_, out), = self.run([f"ea_list {q(path)}"])
        names = re.findall(r"^\s+([\w.]+)\s+\(\d+\)", out, re.M)
        vals = {}
        for i, n in enumerate(names):
            dst = os.path.join(tmpdir, f"ea_{abs(hash((path, n)))}_{i}")
            self.run([f"ea_get -f {q(dst)} {q(path)} {n}"])
            with open(dst, "rb") as f:
                vals[n] = f.read()
            os.unlink(dst)
        return vals

    # ---- writing ---------------------------------------------------------
    def remove(self, paths):
        """Recursive delete. Returns (deleted, missing)."""
        cmds, done, missing = [], [], []
        for p in paths:
            t = self.tree(p)
            if t is None:
                missing.append(p)
                continue
            files, dirs = t
            cmds += [f"rm {q(f)}" for f in files] + [f"rmdir {q(d)}" for d in dirs]
            done.append(p)
        self.run(cmds, write=True)
        left = [p for p, s in self.stat_many(done).items() if s is not None] if done else []
        if left:
            raise Ext4Error(f"still present after deleting: {left}")
        return done, missing

    def _attr_cmds(self, path, typ, perm, uid, gid, xattrs, tmpdir):
        cmds = [f"sif {q(path)} mode 0{TYPE_BITS[typ] | perm:o}",
                f"sif {q(path)} uid {uid}", f"sif {q(path)} gid {gid}"]
        for i, (name, val) in enumerate(xattrs.items()):
            src = os.path.join(tmpdir, f"set_{abs(hash((path, name)))}_{i}")
            with open(src, "wb") as f:
                f.write(val)
            cmds.append(f"ea_set -f {q(src)} {q(path)} {name}")
        return cmds

    def write_file(self, path, data, like=None, perm=None):
        """Create or replace a regular file with `data` (bytes).

        If it already exists, its mode, owner and xattrs are kept. If it is new, they are copied
        from `like` (another path in the image), with an optional `perm` for the mode.
        """
        with tempfile.TemporaryDirectory() as tmp:
            old = self.stat(path)
            ref = path if old else like
            if ref is None:
                raise Ext4Error(f"{path}: new file without an attribute reference (like=)")
            st = old or self.stat(ref)
            if st is None or st["type"] != "regular":
                raise Ext4Error(f"{ref}: reference does not exist or is not a regular file")
            xa = self.xattrs(ref, tmp)
            src = os.path.join(tmp, "payload")
            with open(src, "wb") as f:
                f.write(data)
            os.chmod(src, 0o644)
            cmds = ([f"rm {q(path)}"] if old else []) + [f"write {q(src)} {q(path)}"]
            cmds += self._attr_cmds(path, "regular", st["perm"] if perm is None else perm, st["uid"], st["gid"], xa, tmp)
            self.run(cmds, write=True)
            new = self.stat(path)
            want_perm = st["perm"] if perm is None else perm
            if (new is None or new["size"] != len(data) or new["perm"] != want_perm
                    or new["uid"] != st["uid"] or new["gid"] != st["gid"] or self.xattrs(path, tmp) != xa):
                raise Ext4Error(f"{path}: attributes do not match after writing ({new})")
            if self.read(path) != data:
                raise Ext4Error(f"{path}: the content read back does not match what was written")

    def mkdir(self, path, like):
        with tempfile.TemporaryDirectory() as tmp:
            st = self.stat(like)
            if st is None or st["type"] != "directory":
                raise Ext4Error(f"{like}: reference does not exist or is not a directory")
            xa = self.xattrs(like, tmp)
            self.run([f"mkdir {q(path)}"] + self._attr_cmds(path, "directory", st["perm"], st["uid"], st["gid"], xa, tmp),
                     write=True)

    # ---- verification ----------------------------------------------------
    def fsck(self, repair=False):
        """e2fsck -fn (or -fy). Returns (exit code, output)."""
        p = subprocess.run(["e2fsck", "-fy" if repair else "-fn", self.path], env=ENV, capture_output=True, text=True)
        return p.returncode, (p.stdout + p.stderr).strip()

    def free_blocks(self):
        p = subprocess.run(["dumpe2fs", "-h", self.path], env=ENV, capture_output=True, text=True)
        m = re.search(r"^Free blocks:\s+(\d+)", p.stdout, re.M)
        b = re.search(r"^Block size:\s+(\d+)", p.stdout, re.M)
        return int(m.group(1)) * int(b.group(1))


# ---- text utilities ------------------------------------------------------
def edit_props(text, changes, remove=()):
    """Change/add keys in a build.prop. Returns (text, [change descriptions])."""
    lines, notes, seen = text.split("\n"), [], set()
    for i, line in enumerate(lines):
        m = re.match(r"^([A-Za-z0-9_.\-]+)=(.*)$", line)
        if not m:
            continue
        k, v = m.group(1), m.group(2)
        if k in remove:
            lines[i] = None
            notes.append(f"- {k}={v}")
        elif k in changes:
            if k in seen:
                lines[i] = None
                continue
            seen.add(k)
            if v != changes[k]:
                lines[i] = f"{k}={changes[k]}"
                notes.append(f"{k}: {v} -> {changes[k]}")
    add = [k for k in changes if k not in seen]
    out = [l for l in lines if l is not None]
    if add:
        while out and out[-1] == "":
            out.pop()
        out += [f"{k}={changes[k]}" for k in add] + [""]
        notes += [f"+ {k}={changes[k]}" for k in add]
    return "\n".join(out), notes

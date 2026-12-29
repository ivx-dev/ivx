"""ivxemu.logcopy: a running guest's logs (/data/ivx-log) kept on this machine, in its run directory's logs/ (#14).

The guest's kernel mounts no share (no 9p, no virtiofs), so the copy goes over the ssh by which ivxemu enters the guest: one
connection of its own (a ControlMaster in a folder of its own, never one of this machine's SSH settings) for every pass, about
every 10 s. In the guest it only reads: find lists, tar sends what changed (no rsync there); nothing is installed, changed or
left in it.

- logs/ is a mirror: a file that the guest has rotated away goes here too, so the folder is as big as the guest's own. What
  changed (size or time) comes again, whole.
- When the guest is off, unreachable, or has no /data/ivx-log, the copy stays as it is and the next pass tries again.
- A name with "." or "..", an absolute one, a link or anything but a file or a folder is never taken; the copy writes only
  under logs/, through no link that may be there (every folder is opened without following one).
- logs/ is 0700, its folders 0700 and its files 0600: for this machine's account that runs the guest, whatever the guest's
  modes were.

It runs as a process of its own (launch), beside a guest that demo start starts, or for one that runs already
(demo logs), and ends when the guest ends.
"""
import argparse
import errno
import os
import pathlib
import shlex
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

SOURCE = "/data/ivx-log"
FOLDER = "logs"
PID = "logcopy.pid"
LOG = "logcopy.log"
EVERY = 10.0
NO_FOLDER = 3                   # the listing's exit code when the guest has no SOURCE
PART = ".ivxemu-copying"        # a file being written; never one of the guest's
CHUNK = 1 << 16


class Unreachable(Exception):
    pass


def listing_script(source=SOURCE):
    """Every file and folder below source, with size and time, NUL-separated. find does not follow links (-P), and lists none."""
    return (f"cd {shlex.quote(source)} 2>/dev/null || exit {NO_FOLDER}; "
            r"exec find . -xdev -mindepth 1 \( -type d -o -type f \) -printf '%y %s %T@ %p\0'")


def sending_script(source=SOURCE):
    """The files named on the input (NUL-separated), as a tar on the output; a folder is not gone into, a link is sent as
    a link (and not taken here)."""
    return f"cd {shlex.quote(source)} && exec tar -cf - --no-recursion --null -T -"


def parts(name):
    """A guest's name as the folders and file below logs/, or None for one that is not taken."""
    if name.startswith("./"):
        name = name[2:]
    if not name or name.startswith("/") or "\0" in name:
        return None
    p = name.split("/")
    return None if any(x in ("", ".", "..", PART) for x in p) else p


def nanoseconds(text):
    whole, _, frac = text.partition(".")
    return int(whole) * 1_000_000_000 + int((frac + "000000000")[:9] or 0)


def parse_listing(out):
    """{parts tuple: ("d"|"f", size, mtime_ns)} from find's output; what does not parse or is not taken is left out."""
    seen = {}
    for entry in out.split(b"\0"):
        if not entry:
            continue
        try:
            kind, size, mtime, name = entry.decode("utf-8", "surrogateescape").split(" ", 3)
            got = (kind, int(size), nanoseconds(mtime))
        except ValueError:
            continue
        p = parts(name)
        if p is None or kind not in ("d", "f"):
            continue
        seen[tuple(p)] = got
    # a file below something that is no folder of the listing is not taken
    return {p: v for p, v in seen.items() if all(seen.get(p[:i], ("",))[0] == "d" for i in range(1, len(p)))}


# ---- writing under logs/, by folder descriptors ------------------------------------------------------------------------

def _open_dir(fd, name):
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)


def _remove(fd, name):
    """name in the folder fd, whatever it is; a folder with all in it. A link is removed, never followed."""
    try:
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode):
        sub = _open_dir(fd, name)
        try:
            for inner in os.listdir(sub):
                _remove(sub, inner)
        finally:
            os.close(sub)
        os.rmdir(name, dir_fd=fd)
    else:
        os.unlink(name, dir_fd=fd)


def _folder(root, path, make=True):
    """The descriptor of logs/path, made 0700 where it is not; something in the way that is no folder (a link too) is
    removed. None when it is not there and make is False."""
    fd = os.dup(root)
    try:
        for name in path:
            try:
                nfd = _open_dir(fd, name)
            except FileNotFoundError:
                if not make:
                    return os.close(fd)
                os.mkdir(name, 0o700, dir_fd=fd)
                nfd = _open_dir(fd, name)
            except OSError as e:
                if e.errno not in (errno.ELOOP, errno.ENOTDIR) or not make:
                    raise
                _remove(fd, name)
                os.mkdir(name, 0o700, dir_fd=fd)
                nfd = _open_dir(fd, name)
            os.close(fd)
            fd = nfd
        os.fchmod(fd, 0o700)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _local(root, p):
    """(size, mtime_ns) of the file logs/p, or None (not there, or no plain file)."""
    fd = _folder(root, p[:-1], make=False) if len(p) > 1 else os.dup(root)
    if fd is None:
        return None
    try:
        st = os.stat(p[-1], dir_fd=fd, follow_symlinks=False)
        return (st.st_size, st.st_mtime_ns) if stat.S_ISREG(st.st_mode) else None
    except (FileNotFoundError, NotADirectoryError):
        return None
    finally:
        os.close(fd)


class Cut(Exception):
    """The guest's tar ended before the file did: the guest went in the middle of a copy."""


def _write(root, p, member, data, mtime_ns):
    fd = _folder(root, p[:-1])
    try:
        _remove(fd, PART)
        out = os.open(PART, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            left = member.size
            while left:
                chunk = data.read(min(CHUNK, left))
                if not chunk:
                    raise Cut(f"{'/'.join(p)}: {member.size - left} of {member.size} bytes")
                os.write(out, chunk)
                left -= len(chunk)
            os.fchmod(out, 0o600)
            os.utime(out, ns=(mtime_ns, mtime_ns))
        finally:
            os.close(out)
        try:
            st = os.stat(p[-1], dir_fd=fd, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                _remove(fd, p[-1])
        except FileNotFoundError:
            pass
        os.rename(PART, p[-1], src_dir_fd=fd, dst_dir_fd=fd)
    except BaseException:
        try:
            os.unlink(PART, dir_fd=fd)
        except FileNotFoundError:
            pass
        raise
    finally:
        os.close(fd)


def _prune(root, listing, path=()):
    """What logs/ has and the guest's listing has not: removed. Our own part files stay out of this (written anew)."""
    fd = _folder(root, path, make=False) if path else os.dup(root)
    if fd is None:
        return 0
    gone = 0
    try:
        for name in os.listdir(fd):
            here = (*path, name)
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            kind = listing.get(here, ("",))[0]
            if stat.S_ISDIR(st.st_mode) and kind == "d":
                gone += _prune(root, listing, here)
            elif not (stat.S_ISREG(st.st_mode) and kind == "f"):
                _remove(fd, name)
                gone += 1
    finally:
        os.close(fd)
    return gone


# ---- the guest ---------------------------------------------------------------------------------------------------------

class Ssh:
    """The guest's ssh, one connection kept for every pass: a ControlMaster of this copy's own."""

    def __init__(self, port, timeout=60.0, user="root"):
        from ivxemu import shell
        self.port, self.timeout, self.at = port, timeout, f"{user}@127.0.0.1"
        self.dir = tempfile.mkdtemp(prefix="ivxemu-logs-")         # 0700, short enough for a socket's name
        self.sock = os.path.join(self.dir, "ssh")
        self.master = None
        self.args = ["ssh", "-q", *shell.login(), "-p", str(port), "-S", self.sock,
                     "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
                     "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2"]

    def _up(self):
        if self.master and self.master.poll() is None and os.path.exists(self.sock):
            return
        self.close(keep_dir=True)
        self.master = subprocess.Popen([*self.args, "-M", "-N", "-o", "ControlPersist=no", self.at],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 10
        while time.monotonic() < end and self.master.poll() is None and not os.path.exists(self.sock):
            time.sleep(0.1)
        if not os.path.exists(self.sock):
            self.close(keep_dir=True)
            raise Unreachable("no connection")

    def open(self, script):
        self._up()
        # ControlMaster=no: through the kept one; never a master of its own
        return subprocess.Popen([*self.args, "-o", "ControlMaster=no", self.at, script],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def close(self, keep_dir=False):
        if self.master and self.master.poll() is None:
            self.master.terminate()
            try:
                self.master.wait(5)
            except subprocess.TimeoutExpired:
                self.master.kill()
                self.master.wait()
        self.master = None
        try:
            os.unlink(self.sock)
        except FileNotFoundError:
            pass
        if not keep_dir:
            try:
                os.rmdir(self.dir)
            except OSError:
                pass


def _ask(guest, script, given=b"", timeout=60.0):
    """(exit code, output) of a script in the guest; a timeout ends it."""
    p = guest.open(script)
    threading.Thread(target=_feed, args=(p.stdin, given), daemon=True).start()
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    try:
        out = p.stdout.read()
        p.wait()
    finally:
        timer.cancel()
        p.stdout.close()
    if p.returncode < 0:
        raise Unreachable("timed out")
    return p.returncode, out


def _feed(pipe, data):
    try:
        pipe.write(data)
    except (BrokenPipeError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except (BrokenPipeError, ValueError):
            pass


class Copy:
    """One guest's logs into a folder: pass() once, as often as asked."""

    def __init__(self, guest, folder, source=SOURCE, timeout=60.0):
        self.guest, self.folder, self.source, self.timeout = guest, pathlib.Path(folder), source, timeout

    def _root(self):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.fchmod(fd, 0o700)
        return fd

    def pass_(self):
        """{"copied": n, "removed": n, "state": "ok" | "no folder" | "unreachable" | "not written", "error": text}"""
        try:
            code, out = _ask(self.guest, listing_script(self.source), timeout=self.timeout)
        except (Unreachable, OSError) as e:
            return {"state": "unreachable", "copied": 0, "removed": 0, "error": str(e)}
        if code == NO_FOLDER:
            return {"state": "no folder", "copied": 0, "removed": 0, "error": ""}
        if code != 0:
            return {"state": "unreachable", "copied": 0, "removed": 0, "error": f"listing ended with {code}"}
        listing = parse_listing(out)
        try:
            root = self._root()
        except OSError as e:
            return {"state": "not written", "copied": 0, "removed": 0, "error": e.strerror or str(e)}
        try:
            removed = _prune(root, listing)
            wanted = {p: v for p, v in listing.items() if v[0] == "f" and _local(root, p) != (v[1], v[2])}
            for p, v in listing.items():
                if v[0] == "d":
                    os.close(_folder(root, p))
            copied, error = self._fetch(root, wanted) if wanted else (0, "")
        except OSError as e:                    # this machine's side: its disk is full, say. The next pass tries again
            return {"state": "not written", "copied": 0, "removed": 0, "error": e.strerror or str(e)}
        finally:
            os.close(root)
        return {"state": "ok" if not error else "unreachable", "copied": copied, "removed": removed, "error": error}

    def _fetch(self, root, wanted):
        names = b"".join(("./" + "/".join(p)).encode("utf-8", "surrogateescape") + b"\0" for p in wanted)
        try:
            p = self.guest.open(sending_script(self.source))
        except (Unreachable, OSError) as e:
            return 0, str(e)
        threading.Thread(target=_feed, args=(p.stdin, names), daemon=True).start()
        timer = threading.Timer(self.timeout, p.kill)
        timer.start()
        copied, error = 0, ""
        try:
            with tarfile.open(fileobj=p.stdout, mode="r|") as tar:
                for m in tar:
                    q = parts(m.name)
                    if q is None or not m.isreg() or tuple(q) not in wanted:
                        continue            # a link, a device, a name not asked for: never taken
                    _write(root, q, m, tar.extractfile(m), wanted[tuple(q)][2])
                    copied += 1
        except (tarfile.TarError, Cut, EOFError) as e:
            error = f"the copy was cut: {e}"
        finally:
            timer.cancel()
            p.stdout.close()
            if p.poll() is None:
                p.kill()
            p.wait()
        return copied, error


# ---- its process -------------------------------------------------------------------------------------------------------

def guest_runs(run):
    from ivxemu import demo
    return bool(demo.running(pathlib.Path(run)))


def copier_pid(run):
    """The process that copies this run directory's guest's logs, or 0."""
    try:
        pid = int((pathlib.Path(run) / PID).read_text())
        line = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return 0
    return pid if b"ivxemu.logcopy" in line and os.fsencode(str(pathlib.Path(run).resolve())) in line else 0


def launch(run, port):
    """The copy for the guest of run, as a process of its own that ends with the guest. 0 when one runs already."""
    run = pathlib.Path(run).resolve()
    if copier_pid(run):
        return 0
    with open(run / LOG, "a") as log:
        p = subprocess.Popen([sys.executable, "-B", "-m", "ivxemu.logcopy", str(run), "--port", str(port)],
                             cwd=pathlib.Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL,
                             stdout=log, stderr=log, start_new_session=True)
    threading.Thread(target=p.wait, daemon=True).start()
    return p.pid


def end(run):
    """The copy of run's guest ends; its copy stays."""
    pid = copier_pid(run)
    if pid:
        os.kill(pid, signal.SIGTERM)
        until = time.monotonic() + 10
        while copier_pid(run) and time.monotonic() < until:
            time.sleep(0.1)
    (pathlib.Path(run) / PID).unlink(missing_ok=True)
    return bool(pid)


def main(argv=None):
    a = argparse.ArgumentParser(prog="ivxemu.logcopy", description=__doc__.split("\n")[0])
    a.add_argument("run", help="the guest's run directory: the copy goes to its logs/")
    a.add_argument("--port", type=int, required=True, help="the guest's ssh port on 127.0.0.1")
    a.add_argument("--every", type=float, default=EVERY)
    a = a.parse_args(argv)
    run = pathlib.Path(a.run).resolve()
    if copier_pid(run) not in (0, os.getpid()):
        print(f"{time.strftime('%F %T')} the copy runs already", flush=True)
        return 0
    (run / PID).write_text(str(os.getpid()))
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    guest = Ssh(a.port)
    copy = Copy(guest, run / FOLDER)
    said = ""
    try:
        while not stop.is_set() and guest_runs(run):
            got = copy.pass_()
            now = got["state"]
            if now != said:             # a change only: an unreachable guest is tried again quietly
                print(f"{time.strftime('%F %T')} {now}{': ' + got['error'] if got['error'] else ''}", flush=True)
                said = now
            stop.wait(a.every)
    finally:
        guest.close()
        try:
            if int((run / PID).read_text()) == os.getpid():     # a copy started after this one keeps its own
                (run / PID).unlink()
        except (OSError, ValueError):
            pass
        print(f"{time.strftime('%F %T')} ended; the copy stays in {run / FOLDER}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Small mandatory bubblewrap boundary. Runtime roots must be staged, never '/'."""
import pathlib


def command(runtime, role, module, mounts=()):
    runtime = pathlib.Path(runtime).resolve(strict=True)
    if role not in ("client", "gateway") or not (runtime / "runtime/bin/python3").is_file():
        raise ValueError("dedicated staged runtime required")
    args = ["bwrap", "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
            "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv",
            "--proc", "/proc", "--dev", "/dev", "--size", "16777216", "--tmpfs", "/scratch", "--chdir", "/scratch",
            "--setenv", "PYTHONHOME", "/runtime", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            "--setenv", "PATH", "/runtime/bin", "--ro-bind", str(runtime / "runtime"), "/runtime"]
    if role == "client":
        args.append("--unshare-net")
    for source in sorted((runtime / "system").rglob("*")):
        if source.is_file():
            args += ["--ro-bind", str(source), "/" + str(source.relative_to(runtime / "system"))]
    for source, destination, writable in mounts:
        if destination not in ("/config", "/public", "/audit") or (writable and (role != "gateway" or destination != "/audit")):
            raise ValueError("mount outside fixed contract")
        if role == "client" and destination != "/public":
            raise ValueError("client mount forbidden")
        args += ["--bind" if writable else "--ro-bind", str(pathlib.Path(source).resolve(strict=True)), destination]
    return args + ["/runtime/bin/python3", "-I", "-m", module]

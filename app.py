import os
import re
import uuid
import json
import stat
import threading
import queue
import time
import shlex
import itertools
from pathlib import PurePosixPath
from typing import List, Dict, Any, Optional, Set

from flask import (
    Flask, request, jsonify, session,
    render_template, send_file, Response, stream_with_context
)

try:
    import paramiko
except ImportError:
    paramiko = None

app = Flask(__name__)
app.secret_key = os.urandom(32)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024 * 1024  # 2 GB upload limit

# ── In-memory store: session_id → SSHClient ──────────────────────────────────
_ssh_store: dict = {}  # session_id → paramiko.SSHClient
_log_queues: dict[str, queue.Queue] = {}
UPLOAD_TMP = os.path.join(os.path.dirname(__file__), "uploads")
DOWNLOAD_TMP = os.path.join(os.path.dirname(__file__), "downloads")
os.makedirs(UPLOAD_TMP, exist_ok=True)
os.makedirs(DOWNLOAD_TMP, exist_ok=True)

ALLOWED_COMMANDS = {"ltahdr", "xtract", "ls"}


# ── Helpers ───────────────────────────────────────────────────────────────────
def _sid() -> str:
    if "sid" not in session:
        session["sid"] = str(uuid.uuid4())
    return session["sid"]


def _ssh():
    return _ssh_store.get(_sid())


def _lq(sid: Optional[str] = None) -> queue.Queue:
    if sid is None:
        sid = _sid()
    if sid not in _log_queues:
        _log_queues[sid] = queue.Queue()
    return _log_queues[sid]


def _push_log(msg: str, sid: Optional[str] = None):
    _lq(sid).put(msg)


def _safe_filename(name: str) -> str:
    """Strip directory traversal and shell-dangerous chars."""
    name = os.path.basename(name)
    name = re.sub(r"[^A-Za-z0-9._\-]", "_", name)
    return name


def _safe_path(path: str) -> str:
    """Allow reasonable remote paths: letters, digits, /, -, _, ., ~, space. Prevents .. traversal."""
    if not path:
        return "."
    if ".." in path:
        raise ValueError(f"Directory traversal (..) is not allowed: {path!r}")
    # Allow: letters, digits, /, ., _, -, ~, space
    if re.search(r"[^A-Za-z0-9/._~\- ]", path):
        raise ValueError(f"Unsafe characters in path: {path!r}")
    return path.strip()


def _parse_ltahdr(output: str) -> dict:
    """Parse ltahdr output into structured data."""
    result: dict = {
        "raw": output,
        "scans": [],
        "antennas": [],
        "baselines": [],
        "objects": [],
        "info_lines": [],
    }
    antennas = set()
    objects = set()
    scans = set()
    
    in_scan_table = False
    lines = output.splitlines()

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("VERSION"):
            continue
            
        # 1. Antennas from SMP lines
        if "SMP" in stripped and "=" in stripped:
            m_ant = re.search(r"SMP\d*\s*=\s*(\S+)", stripped)
            if m_ant:
                ant = m_ant.group(1).split(',')[0].strip()
                if ant and ant.lower() not in ["none", ""]:
                    antennas.add(ant)

        # 2. Detect Table Header
        if re.search(r"SCN\s+OBJECT|SCN\s+SOURCE|SCAN\s+OBJ", stripped, re.IGNORECASE):
            in_scan_table = True
            continue

        # 3. Parse Table Rows
        if in_scan_table:
            parts = stripped.split()
            if parts and re.match(r"^\d+$", parts[0]):
                scans.add(int(parts[0]))
                if len(parts) > 1:
                    obj = parts[1]
                    if obj and obj.lower() not in ["none", "unknown", "-", "object", "source", "date"]:
                        objects.add(obj)
            elif not any(c.isalnum() for c in stripped):
                continue
            else:
                pass

        # 4. Fallback/Detailed Regex
        m_s = re.search(r"\b(?:SCAN|SCN)\s*[=:# ]\s*(\d+)", stripped, re.IGNORECASE)
        if m_s:
            scans.add(int(m_s.group(1)))
            
        m_o = re.search(r"\b(?:SOURCE|OBJECT|OBJ)\s*[=:# ]\s*(\S+)", stripped, re.IGNORECASE)
        if m_o:
            obj_val = m_o.group(1).strip(" '\"")
            if obj_val and obj_val.lower() not in ["none", "unknown", "-", "object", "source"]:
                objects.add(obj_val)

        result["info_lines"].append(stripped)

    result["antennas"] = sorted(list(antennas))
    result["scans"]    = sorted(list(scans))
    result["objects"]  = sorted(list(objects))
    result["baselines"] = []
    return result


# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/connect", methods=["POST"])
def api_connect():
    if paramiko is None:
        return jsonify({"ok": False, "error": "paramiko not installed"}), 500

    data = request.get_json(force=True)
    host = (data.get("host") or "").strip()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    if not host or not username:
        return jsonify({"ok": False, "error": "Host and username are required."}), 400

    # Close any existing connection for this session
    sid = _sid()
    old = _ssh_store.pop(sid, None)
    if old:
        try:
            old.close()
        except Exception:
            pass

    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(hostname=host, username=username, password=password, timeout=15)
        _ssh_store[sid] = client
        return jsonify({"ok": True, "message": f"Connected to {host} as {username}"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 401


@app.route("/api/disconnect", methods=["POST"])
def api_disconnect():
    sid = _sid()
    client = _ssh_store.pop(sid, None)
    if client:
        try:
            client.close()
        except Exception:
            pass
    return jsonify({"ok": True})


@app.route("/api/list-files", methods=["POST"])
def api_list_files():
    ssh = _ssh()
    if not ssh:
        return jsonify({"ok": False, "error": "Not connected"}), 401

    data = request.get_json(force=True) or {}
    remote_dir = data.get("dir", ".") or "."
    try:
        remote_dir = _safe_path(remote_dir)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    try:
        sftp = ssh.open_sftp()
        try:
            sftp.chdir(remote_dir)
        except Exception:
            pass
        items = sftp.listdir_attr(".")
        files = []
        for item in items:
            is_dir = stat.S_ISDIR(item.st_mode) if item.st_mode else False
            size_bytes = item.st_size or 0
            if size_bytes < 1024:
                size_str = f"{size_bytes} B"
            elif size_bytes < 1024 ** 2:
                size_str = f"{size_bytes/1024:.1f} KB"
            elif size_bytes < 1024 ** 3:
                size_str = f"{size_bytes/1024**2:.1f} MB"
            else:
                size_str = f"{size_bytes/1024**3:.2f} GB"

            mtime = item.st_mtime
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)) if mtime else "-"
            files.append({
                "name": item.filename,
                "size": size_str,
                "modified": ts,
                "is_dir": is_dir,
                "is_lta": item.filename.endswith(".lta"),
            })
        sftp.close()
        files.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        return jsonify({"ok": True, "files": files, "cwd": remote_dir})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/upload", methods=["POST"])
def api_upload():
    ssh = _ssh()
    if not ssh:
        return jsonify({"ok": False, "error": "Not connected"}), 401

    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No file part"}), 400

    f = request.files["file"]
    safe_name = _safe_filename(f.filename)
    if not safe_name:
        return jsonify({"ok": False, "error": "Invalid filename"}), 400

    local_tmp = os.path.join(UPLOAD_TMP, safe_name)
    f.save(local_tmp)

    try:
        sftp = ssh.open_sftp()
        remote_path = f"./{safe_name}"
        sftp.put(local_tmp, remote_path)
        sftp.close()
        os.remove(local_tmp)
        return jsonify({"ok": True, "filename": safe_name, "remote_path": remote_path})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/ltahdr", methods=["POST"])
def api_ltahdr():
    ssh = _ssh()
    if not ssh:
        return jsonify({"ok": False, "error": "Not connected"}), 401

    data = request.get_json(force=True) or {}
    filename = data.get("filename", "").strip()
    if not filename:
        return jsonify({"ok": False, "error": "No filename provided"}), 400

    try:
        safe_name = _safe_path(filename)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
        
    cmd = f"ltahdr -i {shlex.quote(safe_name)} -g"

    try:
        stdin, stdout, stderr = ssh.exec_command(cmd)
        stdout.channel.recv_exit_status()
        out = stdout.read().decode(errors="replace")
        err = stderr.read().decode(errors="replace")

        # Also get basic info without -g flag
        cmd2 = f"ltahdr -i {shlex.quote(safe_name)}"
        _, stdout2, stderr2 = ssh.exec_command(cmd2)
        stdout2.channel.recv_exit_status()
        out2 = stdout2.read().decode(errors="replace")

        combined = out2 + "\n" + out
        parsed = _parse_ltahdr(combined)
        raw_lines: list[str] = []
        all_lines: list[str] = out2.splitlines()
        i = 0
        while i < len(all_lines):
            line = all_lines[i]
            stripped = line.strip()
            
            if stripped.startswith("VERSION"):
                i += 1
                continue
            
            if re.search(r"SCN\s+OBJECT\s+RA", line, re.IGNORECASE):
                # Header row
                header_cols = ["SCN", "OBJECT", "RA(MEAN)", "DEC(MEAN)", "DATE", "IST", "RF(MHz)", "CW(kHz)", "Nrecs"]
                header = "{:<5}{:<15}{:<15}{:<16}{:<14}{:<11}{:<10}{:<10}{:<6}".format(*header_cols)
                raw_lines.append(header)
                i += 1
                # Process subsequent scan rows
                while i < len(all_lines):
                    line_to_parse = all_lines[i]
                    row_stripped = line_to_parse.strip()
                    if not row_stripped:
                        i += 1
                        continue
                        
                    # Stop if we hit a non-data line (doesn't start with digit)
                    if not re.match(r"^\s*\d+", line_to_parse):
                        break
                    
                    part1 = row_stripped.split()
                    i += 1
                    
                    # Try to merge next line if the row is split (less than 9 columns)
                    if i < len(all_lines):
                        next_line = all_lines[i]
                        next_stripped = next_line.strip()
                        if next_stripped and len(part1) < 9 and not re.match(r"^\s*\d+", next_line):
                            part2 = next_stripped.split()
                            part1.extend(part2)
                            i += 1
                    
                    if len(part1) >= 9:
                        row = f"{part1[0]:<5}{part1[1]:<15}{part1[2]:<15}{part1[3]:<16}{part1[4]:<14}{part1[5]:<11}{part1[6]:<10}{part1[7]:<10}{part1[8]:<6}"
                        raw_lines.append(row)
                    else:
                        raw_lines.append(" ".join(part1))
                continue
            
            raw_lines.append(line)
            i += 1
            
        parsed["raw"] = "\n".join(raw_lines)
        parsed["stderr"] = err

        return jsonify({"ok": True, "data": parsed})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/convert", methods=["POST"])
def api_convert():
    ssh = _ssh()
    if not ssh:
        return jsonify({"ok": False, "error": "Not connected"}), 401

    data = request.get_json(force=True) or {}
    try:
        in_file = _safe_path(data.get("in_file", "").strip())
        out_file = _safe_path(data.get("out_file", "").strip())
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
        
    # Base parameters
    scans = (data.get("scans") or "").strip()
    objects = (data.get("objects") or "").strip()
    baselines = (data.get("baselines") or "").strip()
    antennas = (data.get("antennas") or "").strip()
    
    # Advanced parameters
    c_start = str(data.get("chan_start") or "").strip()
    c_stop  = str(data.get("chan_stop") or "").strip()
    c_step  = str(data.get("chan_step") or "").strip()
    integ   = (data.get("integ") or "").strip()
    norm    = (data.get("norm") or "1")
    fmt     = (data.get("fmt") or 'chan{cno;base{a%11.4f;p%7.1f};\\n}').strip()

    if not in_file or not out_file:
        return jsonify({"ok": False, "error": "in_file and out_file are required"}), 400

    # Validate/Convert scans format
    scans_val = ""
    if scans:
        if re.match(r"^\d+$", scans):
            scans_val = scans
        elif re.match(r"^\[\s*\d+\s*,\s*\d+\s*\]$", scans):
            try:
                parts = scans.strip("[]").split(",")
                n, m = int(parts[0].strip()), int(parts[1].strip())
                scans_val = ",".join(str(i) for i in range(n, m + 1))
            except Exception:
                return jsonify({"ok": False, "error": "Invalid scans range format"}), 400
        else:
            # Pass as-is if it doesn't match our special formats, 
            # might be a custom list like "1,2,5"
            scans_val = scans

    # Channels: Join non-empty parts with commas
    chan_parts = [p for p in [c_start, c_stop, c_step] if p]
    chan_val = ",".join(chan_parts)

    # Prepare the fmt string:
    # We want it to arrive at xtract as exactly what the user typed.
    # We use \\\\ to ensure a single \ survives the shell transit in an unquoted heredoc.
    safe_fmt = fmt.replace("\\", "\\\\")

    heredoc_tag = "XTRACT_EOF"
    command_lines = [
        f"xtract <<{heredoc_tag}",
        f"in         = {in_file}",
        f"out        = {out_file}",
        f"scans      = {scans_val}",
        f"object     = {objects}",
        f"timestamps =",
        f"baselines  = {baselines}",
        f"channels   = {chan_val}",
        f"antennas   = {antennas}",
        f"integtime  = {integ}",
        f"normalize  = {norm}",
        f"fmt        = {safe_fmt}",
        f"go",
        f"{heredoc_tag}"
    ]
    command = "\n".join(command_lines)

    sid = _sid()

    def _run(sid_local: str):
        try:
            _push_log(f"[INFO] Starting conversion: {in_file} → {out_file}", sid_local)
            if ssh is None:
                _push_log("[ERROR] SSH session lost.", sid_local)
                _push_log("__DONE__:1:", sid_local)
                return

            stdin, stdout, stderr = ssh.exec_command(command, get_pty=True)
            _push_log(f"[DEBUG] Command executed.", sid_local)
            
            has_error = False
            
            def _stream_output(pipe, prefix):
                nonlocal has_error
                for line in pipe:
                    clean_line = re.sub(r'\x1b\[[0-9;]*[mK]', '', line)
                    stripped = clean_line.strip()
                    if "###Error" in stripped:
                        has_error = True
                    _push_log(f"[{prefix}] {stripped}", sid_local)

            t1 = threading.Thread(target=_stream_output, args=(stdout, "STDOUT"), daemon=True)
            # stderr is usually combined in PTY mode, but we'll monitor both
            t2 = threading.Thread(target=_stream_output, args=(stderr, "STDERR"), daemon=True)
            t1.start()
            t2.start()

            exit_code = stdout.channel.recv_exit_status()
            t1.join(timeout=2)
            t2.join(timeout=2)

            if exit_code == 0 and not has_error:
                _push_log(f"[SUCCESS] Conversion complete. Output: {out_file}", sid_local)
                final_code = 0
            else:
                _push_log(f"[ERROR] xtract failed or reported errors.", sid_local)
                final_code = 1 if exit_code == 0 else exit_code
            
            _push_log(f"__DONE__:{final_code}:{out_file}", sid_local)
        except Exception as ex:
            _push_log(f"[ERROR] {ex}", sid_local)
            _push_log("__DONE__:1:", sid_local)

    threading.Thread(target=_run, args=(sid,), daemon=True).start()
    return jsonify({"ok": True, "message": "Conversion started"})


@app.route("/api/logs")
def api_logs():
    """Server-Sent Events stream for real-time logs."""
    lq = _lq()

    def _generate():
        while True:
            try:
                msg = lq.get(timeout=30)
                yield f"data: {json.dumps(msg)}\n\n"
                if msg.startswith("__DONE__"):
                    break
            except queue.Empty:
                yield "data: __HEARTBEAT__\n\n"

    return Response(
        stream_with_context(_generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/download", methods=["GET", "POST"])
def api_download():
    ssh = _ssh()
    if not ssh:
        return jsonify({"ok": False, "error": "Not connected"}), 401

    if request.method == "POST":
        data = request.get_json(force=True) or {}
        remote_file = data.get("filename", "").strip()
    else:
        remote_file = request.args.get("filename", "").strip()

    if not remote_file:
        return jsonify({"ok": False, "error": "No filename provided"}), 400

    try:
        safe_name = _safe_path(remote_file)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    try:
        sftp = ssh.open_sftp()
        try:
            # Check if file exists and get size
            stat_info = sftp.stat(safe_name)
            file_size = stat_info.st_size
        except Exception:
            sftp.close()
            return jsonify({"ok": False, "error": f"File '{safe_name}' not found on server."}), 404

        def _generate():
            # Use a fresh SFTP session for the generator to be safe
            try:
                g_ssh = _ssh() # Get the client again
                if not g_ssh: return
                with g_ssh.open_sftp() as g_sftp:
                    with g_sftp.open(safe_name, "rb") as remote_f:
                        remote_f.prefetch() # Speed up reads
                        while True:
                            chunk = remote_f.read(256 * 1024) # 256KB chunks
                            if not chunk:
                                break
                            yield chunk
            except Exception as e:
                print(f"Streaming error: {e}")

        return Response(
            stream_with_context(_generate()),
            mimetype="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}"',
                "Content-Length": str(file_size),
                "Cache-Control": "no-cache"
            }
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/status", methods=["GET"])
def api_status():
    ssh = _ssh()
    connected = False
    if ssh:
        try:
            transport = ssh.get_transport()
            connected = transport is not None and transport.is_active()
        except Exception:
            connected = False
    return jsonify({"connected": connected})


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000, threaded=True)

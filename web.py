#!/usr/bin/env python3
"""
TaskForge JIRA — A terminal-aesthetic JIRA client.
Connects to JIRA Cloud via your API token.
Run: python3 web.py
Then open: http://localhost:5050
"""

import base64
import json
from pathlib import Path

import requests as http_requests
from flask import Flask, jsonify, request

CONFIG_PATH = Path(__file__).parent / "config.json"

app = Flask(__name__)


# ─── Config layer ─────────────────────────────────────────────────────────────


def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r") as f:
            return json.load(f)
    return {}


def save_config(cfg):
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)


def jira_headers(cfg):
    token = base64.b64encode(f"{cfg['email']}:{cfg['api_token']}".encode()).decode()
    return {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def jira_url(cfg, path):
    base = cfg["site_url"].rstrip("/")
    return f"{base}/rest/api/3{path}"


def agile_url(cfg, path):
    base = cfg["site_url"].rstrip("/")
    return f"{base}/rest/agile/1.0{path}"


# ─── Config API ───────────────────────────────────────────────────────────────


@app.get("/api/config")
def api_config_get():
    cfg = load_config()
    if cfg.get("email") and cfg.get("api_token") and cfg.get("site_url"):
        return jsonify({"configured": True, "email": cfg["email"], "site_url": cfg["site_url"]})
    return jsonify({"configured": False})


@app.post("/api/config")
def api_config_save():
    data = request.json
    email = data.get("email", "").strip()
    api_token = data.get("api_token", "").strip()
    site_url = data.get("site_url", "").strip().rstrip("/")

    if not all([email, api_token, site_url]):
        return jsonify({"error": "All fields are required"}), 400

    cfg = {"email": email, "api_token": api_token, "site_url": site_url}

    # Test connection
    try:
        r = http_requests.get(jira_url(cfg, "/myself"), headers=jira_headers(cfg), timeout=10)
        if r.status_code != 200:
            return jsonify({"error": f"Auth failed: {r.status_code} — check your credentials"}), 401
        user = r.json()
        cfg["display_name"] = user.get("displayName", email)
        cfg["account_id"] = user.get("accountId", "")
    except http_requests.RequestException as e:
        return jsonify({"error": f"Connection failed: {str(e)}"}), 502

    save_config(cfg)
    return jsonify({"ok": True, "display_name": cfg["display_name"]})


@app.post("/api/config/disconnect")
def api_config_disconnect():
    if CONFIG_PATH.exists():
        CONFIG_PATH.unlink()
    return "", 204


# ─── JIRA Proxy API ──────────────────────────────────────────────────────────


@app.get("/api/projects")
def api_projects():
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    try:
        r = http_requests.get(
            jira_url(cfg, "/project/search"),
            headers=jira_headers(cfg),
            params={"maxResults": 100, "orderBy": "name"},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        projects = [
            {"key": p["key"], "name": p["name"], "id": p["id"]}
            for p in data.get("values", [])
        ]
        return jsonify(projects)
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.get("/api/issues")
def api_issues():
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401

    jql = request.args.get("jql", "assignee = currentUser() ORDER BY updated DESC")
    max_results = request.args.get("maxResults", "50")
    start_at = request.args.get("startAt", "0")

    try:
        r = http_requests.get(
            jira_url(cfg, "/search"),
            headers=jira_headers(cfg),
            params={
                "jql": jql,
                "maxResults": max_results,
                "startAt": start_at,
                "fields": "summary,status,issuetype,priority,assignee,reporter,duedate,updated,created,project,labels,comment",
            },
            timeout=20,
        )
        r.raise_for_status()
        raw = r.json()

        issues = []
        for iss in raw.get("issues", []):
            f = iss["fields"]
            issues.append({
                "key": iss["key"],
                "id": iss["id"],
                "summary": f.get("summary", ""),
                "status": f.get("status", {}).get("name", ""),
                "statusCategory": f.get("status", {}).get("statusCategory", {}).get("key", ""),
                "issuetype": f.get("issuetype", {}).get("name", ""),
                "issuetypeIcon": f.get("issuetype", {}).get("iconUrl", ""),
                "priority": f.get("priority", {}).get("name", "") if f.get("priority") else "",
                "priorityIcon": f.get("priority", {}).get("iconUrl", "") if f.get("priority") else "",
                "assignee": f.get("assignee", {}).get("displayName", "Unassigned") if f.get("assignee") else "Unassigned",
                "assigneeAvatar": f.get("assignee", {}).get("avatarUrls", {}).get("24x24", "") if f.get("assignee") else "",
                "reporter": f.get("reporter", {}).get("displayName", "") if f.get("reporter") else "",
                "duedate": f.get("duedate"),
                "project": f.get("project", {}).get("key", ""),
                "projectName": f.get("project", {}).get("name", ""),
                "labels": f.get("labels", []),
                "updated": f.get("updated", ""),
                "created": f.get("created", ""),
                "commentCount": f.get("comment", {}).get("total", 0) if f.get("comment") else 0,
            })

        return jsonify({
            "issues": issues,
            "total": raw.get("total", 0),
            "startAt": raw.get("startAt", 0),
            "maxResults": raw.get("maxResults", 50),
        })
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.get("/api/issues/<key>")
def api_issue_detail(key):
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    try:
        r = http_requests.get(
            jira_url(cfg, f"/issue/{key}"),
            headers=jira_headers(cfg),
            params={"fields": "summary,description,status,issuetype,priority,assignee,reporter,duedate,updated,created,project,labels,comment"},
            timeout=15,
        )
        r.raise_for_status()
        return jsonify(r.json())
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.get("/api/issues/<key>/transitions")
def api_transitions(key):
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    try:
        r = http_requests.get(
            jira_url(cfg, f"/issue/{key}/transitions"),
            headers=jira_headers(cfg),
            timeout=10,
        )
        r.raise_for_status()
        transitions = [
            {"id": t["id"], "name": t["name"], "to": t.get("to", {}).get("name", "")}
            for t in r.json().get("transitions", [])
        ]
        return jsonify(transitions)
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.post("/api/issues/<key>/transitions")
def api_do_transition(key):
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    data = request.json
    try:
        r = http_requests.post(
            jira_url(cfg, f"/issue/{key}/transitions"),
            headers=jira_headers(cfg),
            json={"transition": {"id": data["transitionId"]}},
            timeout=10,
        )
        r.raise_for_status()
        return "", 204
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.post("/api/issues")
def api_create_issue():
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401

    data = request.json
    fields = {
        "project": {"key": data["project"]},
        "issuetype": {"name": data["issuetype"]},
        "summary": data["summary"],
    }
    if data.get("description"):
        fields["description"] = {
            "type": "doc",
            "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": data["description"]}]}],
        }
    if data.get("priority"):
        fields["priority"] = {"name": data["priority"]}
    if data.get("duedate"):
        fields["duedate"] = data["duedate"]
    if data.get("labels"):
        fields["labels"] = data["labels"]

    try:
        r = http_requests.post(
            jira_url(cfg, "/issue"),
            headers=jira_headers(cfg),
            json={"fields": fields},
            timeout=15,
        )
        r.raise_for_status()
        return jsonify(r.json()), 201
    except http_requests.RequestException as e:
        err_detail = ""
        if hasattr(e, "response") and e.response is not None:
            try:
                err_detail = e.response.json()
            except Exception:
                err_detail = e.response.text
        return jsonify({"error": str(e), "detail": err_detail}), 502


@app.put("/api/issues/<key>")
def api_update_issue(key):
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401

    data = request.json
    fields = {}
    if "summary" in data:
        fields["summary"] = data["summary"]
    if "description" in data:
        fields["description"] = {
            "type": "doc",
            "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": data["description"]}]}],
        }
    if "priority" in data:
        fields["priority"] = {"name": data["priority"]}
    if "duedate" in data:
        fields["duedate"] = data["duedate"] or None
    if "labels" in data:
        fields["labels"] = data["labels"]

    try:
        r = http_requests.put(
            jira_url(cfg, f"/issue/{key}"),
            headers=jira_headers(cfg),
            json={"fields": fields},
            timeout=15,
        )
        r.raise_for_status()
        return "", 204
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.delete("/api/issues/<key>")
def api_delete_issue(key):
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    try:
        r = http_requests.delete(
            jira_url(cfg, f"/issue/{key}"),
            headers=jira_headers(cfg),
            timeout=10,
        )
        r.raise_for_status()
        return "", 204
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.get("/api/issuetypes")
def api_issuetypes():
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401

    project_key = request.args.get("project", "")
    if not project_key:
        return jsonify({"error": "project param required"}), 400

    try:
        r = http_requests.get(
            jira_url(cfg, f"/project/{project_key}"),
            headers=jira_headers(cfg),
            timeout=10,
        )
        r.raise_for_status()
        # Get issue types from project's createmeta
        r2 = http_requests.get(
            jira_url(cfg, f"/issue/createmeta/{project_key}/issuetypes"),
            headers=jira_headers(cfg),
            timeout=10,
        )
        r2.raise_for_status()
        types = [
            {"id": t["id"], "name": t["name"], "subtask": t.get("subtask", False)}
            for t in r2.json().get("issueTypes", r2.json().get("values", []))
        ]
        return jsonify(types)
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.get("/api/boards")
def api_boards():
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    try:
        r = http_requests.get(
            agile_url(cfg, "/board"),
            headers=jira_headers(cfg),
            params={"maxResults": 100},
            timeout=15,
        )
        r.raise_for_status()
        boards = [
            {"id": b["id"], "name": b["name"], "type": b.get("type", "")}
            for b in r.json().get("values", [])
        ]
        return jsonify(boards)
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


@app.get("/api/boards/<int:board_id>/sprints")
def api_sprints(board_id):
    cfg = load_config()
    if not cfg.get("api_token"):
        return jsonify({"error": "Not configured"}), 401
    try:
        r = http_requests.get(
            agile_url(cfg, f"/board/{board_id}/sprint"),
            headers=jira_headers(cfg),
            params={"state": "active,future", "maxResults": 20},
            timeout=15,
        )
        r.raise_for_status()
        sprints = [
            {
                "id": s["id"],
                "name": s["name"],
                "state": s.get("state", ""),
                "startDate": s.get("startDate", ""),
                "endDate": s.get("endDate", ""),
                "goal": s.get("goal", ""),
            }
            for s in r.json().get("values", [])
        ]
        return jsonify(sprints)
    except http_requests.RequestException as e:
        return jsonify({"error": str(e)}), 502


# ─── Frontend ─────────────────────────────────────────────────────────────────


@app.get("/")
def index():
    return HTML


HTML = r"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TaskForge JIRA</title>
<style>
  :root, [data-theme="dark"] {
    --bg: #0d1117;
    --surface: #161b22;
    --surface2: #1c2129;
    --border: #30363d;
    --text: #c9d1d9;
    --text-dim: #8b949e;
    --cyan: #58a6ff;
    --green: #3fb950;
    --red: #f85149;
    --yellow: #d29922;
    --blue: #58a6ff;
    --magenta: #bc8cff;
    --orange: #f0883e;
    --highlight: #1f6feb22;
    --modal-overlay: rgba(0,0,0,0.6);
    --modal-shadow: rgba(0,0,0,0.4);
    --input-bg: #0d1117;
  }
  [data-theme="light"] {
    --bg: #f6f8fa;
    --surface: #ffffff;
    --surface2: #f0f2f5;
    --border: #d0d7de;
    --text: #1f2328;
    --text-dim: #656d76;
    --cyan: #0969da;
    --green: #1a7f37;
    --red: #cf222e;
    --yellow: #9a6700;
    --blue: #0969da;
    --magenta: #8250df;
    --orange: #bc4c00;
    --highlight: #0969da11;
    --modal-overlay: rgba(0,0,0,0.35);
    --modal-shadow: rgba(0,0,0,0.15);
    --input-bg: #f6f8fa;
  }

  * { margin:0; padding:0; box-sizing:border-box; }

  body {
    background: var(--bg);
    color: var(--text);
    font-family: 'JetBrains Mono','Fira Code','SF Mono','Cascadia Code','Consolas', monospace;
    font-size: 13px;
    min-height: 100vh;
  }

  /* ── Top bar ── */
  .topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 10px 20px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
  }
  .topbar-brand {
    color: var(--cyan);
    font-weight: bold;
    font-size: 15px;
    letter-spacing: 1px;
  }
  .topbar-right {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .topbar-user {
    color: var(--text-dim);
    font-size: 12px;
  }

  /* ── Tabs ── */
  .tabs {
    display: flex;
    gap: 0;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    padding: 0 20px;
  }
  .tab {
    padding: 10px 20px;
    color: var(--text-dim);
    cursor: pointer;
    border-bottom: 2px solid transparent;
    font-family: inherit;
    font-size: 13px;
    background: none;
    border-top: none;
    border-left: none;
    border-right: none;
    transition: all 0.15s;
  }
  .tab:hover { color: var(--text); }
  .tab.active {
    color: var(--cyan);
    border-bottom-color: var(--cyan);
  }

  /* ── Shared ── */
  .container { max-width: 1100px; margin: 0 auto; padding: 20px; }

  .btn {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 7px 14px;
    color: var(--text);
    font-family: inherit;
    font-size: 12px;
    cursor: pointer;
    transition: all 0.15s;
  }
  .btn:hover { border-color: var(--cyan); color: var(--cyan); }
  .btn-primary {
    background: var(--cyan);
    color: var(--bg);
    border-color: var(--cyan);
    font-weight: bold;
  }
  .btn-primary:hover { opacity: 0.85; color: var(--bg); }
  .btn-danger { color: var(--red); }
  .btn-danger:hover { border-color: var(--red); color: var(--red); }
  .btn-sm { padding: 4px 10px; font-size: 11px; }

  input[type="text"], input[type="email"], input[type="password"], input[type="date"],
  select, textarea {
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 8px 12px;
    color: var(--text);
    font-family: inherit;
    font-size: 13px;
    outline: none;
    transition: border-color 0.2s;
    width: 100%;
  }
  input:focus, select:focus, textarea:focus { border-color: var(--cyan); }
  ::placeholder { color: var(--text-dim); }
  textarea { resize: vertical; min-height: 60px; }
  select { cursor: pointer; }

  .form-group { margin-bottom: 14px; }
  .form-label {
    display: block;
    font-size: 11px;
    color: var(--text-dim);
    margin-bottom: 4px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
  }

  /* ── Theme toggle ── */
  .theme-toggle {
    background: none;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 5px 10px;
    color: var(--text-dim);
    font-size: 16px;
    cursor: pointer;
    transition: all 0.15s;
    line-height: 1;
  }
  .theme-toggle:hover { border-color: var(--cyan); color: var(--cyan); }

  /* ── Setup page ── */
  .setup-page {
    max-width: 480px;
    margin: 60px auto;
    padding: 0 20px;
  }
  .setup-logo {
    color: var(--cyan);
    font-size: 10px;
    line-height: 1.2;
    text-align: center;
    white-space: pre;
    margin-bottom: 8px;
  }
  .setup-subtitle {
    text-align: center;
    color: var(--text-dim);
    font-size: 12px;
    margin-bottom: 30px;
  }
  .setup-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 28px;
  }
  .setup-card h2 {
    font-size: 15px;
    margin-bottom: 20px;
    color: var(--text);
  }
  .setup-help {
    font-size: 11px;
    color: var(--text-dim);
    margin-top: 16px;
    line-height: 1.6;
  }
  .setup-help a { color: var(--cyan); text-decoration: none; }
  .setup-help a:hover { text-decoration: underline; }
  .setup-error {
    background: #f8514915;
    border: 1px solid #f8514944;
    color: var(--red);
    padding: 8px 12px;
    border-radius: 6px;
    font-size: 12px;
    margin-bottom: 14px;
    display: none;
  }

  /* ── Board toolbar ── */
  .toolbar {
    display: flex;
    gap: 8px;
    margin-bottom: 16px;
    flex-wrap: wrap;
    align-items: center;
  }
  .toolbar-search {
    flex: 1;
    min-width: 200px;
  }
  .toolbar select { width: auto; min-width: 130px; }

  .filter-pills {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .pill {
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 11px;
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text-dim);
    transition: all 0.15s;
  }
  .pill:hover { border-color: var(--cyan); color: var(--cyan); }
  .pill.active { background: var(--cyan); color: var(--bg); border-color: var(--cyan); }

  /* ── Issue list ── */
  .issue-list { display: flex; flex-direction: column; gap: 2px; }

  .issue-row {
    display: grid;
    grid-template-columns: 90px 1fr 100px 100px 90px 100px;
    align-items: center;
    gap: 10px;
    padding: 10px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 6px;
    cursor: pointer;
    transition: all 0.15s;
    text-decoration: none;
    color: var(--text);
  }
  .issue-row:hover {
    background: var(--highlight);
    border-color: var(--cyan);
  }

  .issue-key {
    font-weight: bold;
    color: var(--cyan);
    font-size: 12px;
  }
  .issue-summary {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .issue-type {
    display: flex;
    align-items: center;
    gap: 4px;
    font-size: 11px;
    color: var(--text-dim);
  }
  .issue-type img { width: 14px; height: 14px; }

  .status-badge {
    font-size: 10px;
    font-weight: bold;
    padding: 3px 8px;
    border-radius: 3px;
    text-transform: uppercase;
    letter-spacing: 0.3px;
    text-align: center;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .status-new { background: #58a6ff22; color: var(--blue); }
  .status-indeterminate { background: #58a6ff22; color: var(--blue); }
  .status-done { background: #3fb95022; color: var(--green); }
  .status-undefined { background: #8b949e22; color: var(--text-dim); }

  .priority-text {
    font-size: 11px;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .priority-text img { width: 14px; height: 14px; }

  .issue-assignee {
    font-size: 11px;
    color: var(--text-dim);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .issue-due {
    font-size: 11px;
    color: var(--text-dim);
  }
  .issue-due.overdue { color: var(--red); font-weight: bold; }

  /* ── Issue list header ── */
  .issue-list-header {
    display: grid;
    grid-template-columns: 90px 1fr 100px 100px 90px 100px;
    gap: 10px;
    padding: 6px 14px;
    font-size: 10px;
    color: var(--text-dim);
    text-transform: uppercase;
    letter-spacing: 0.5px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 4px;
  }

  /* ── Stats bar ── */
  .stats-bar {
    display: flex;
    gap: 16px;
    margin-bottom: 16px;
    font-size: 12px;
    color: var(--text-dim);
  }
  .stats-bar .stat {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .stat-dot {
    width: 8px; height: 8px;
    border-radius: 50%;
    display: inline-block;
  }

  /* ── Detail panel / modal ── */
  .modal-overlay {
    position: fixed;
    inset: 0;
    background: var(--modal-overlay);
    display: flex;
    align-items: flex-start;
    justify-content: center;
    z-index: 200;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.2s ease;
    backdrop-filter: blur(2px);
    overflow-y: auto;
    padding: 40px 20px;
  }
  .modal-overlay.show { opacity: 1; pointer-events: auto; }

  .modal {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 28px;
    max-width: 600px;
    width: 100%;
    box-shadow: 0 8px 32px var(--modal-shadow);
    transform: scale(0.95);
    transition: transform 0.2s ease;
  }
  .modal-overlay.show .modal { transform: scale(1); }

  .modal-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 20px;
  }
  .modal-header h2 {
    font-size: 16px;
    color: var(--text);
    flex: 1;
    margin-right: 12px;
  }
  .modal-close {
    background: none;
    border: none;
    color: var(--text-dim);
    font-size: 20px;
    cursor: pointer;
    padding: 0 4px;
    line-height: 1;
  }
  .modal-close:hover { color: var(--text); }

  .detail-meta {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-bottom: 20px;
  }
  .detail-field {
    font-size: 12px;
  }
  .detail-field-label {
    color: var(--text-dim);
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-bottom: 2px;
  }

  .detail-actions {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    margin-bottom: 16px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--border);
  }

  .transition-btn {
    padding: 5px 14px;
    border-radius: 4px;
    font-size: 11px;
    font-weight: bold;
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--surface2);
    color: var(--text);
    font-family: inherit;
    transition: all 0.15s;
  }
  .transition-btn:hover {
    border-color: var(--green);
    color: var(--green);
  }

  .detail-description {
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 12px;
    font-size: 12px;
    line-height: 1.6;
    color: var(--text);
    min-height: 40px;
    white-space: pre-wrap;
    word-wrap: break-word;
  }

  /* ── Delete modal ── */
  .delete-modal .modal { max-width: 400px; text-align: center; }
  .delete-modal .modal-icon {
    font-size: 28px;
    color: var(--red);
    margin-bottom: 10px;
    font-family: inherit;
  }
  .delete-modal .modal-title { font-size: 16px; font-weight: bold; margin-bottom: 8px; }
  .delete-modal .modal-body { font-size: 13px; color: var(--text-dim); margin-bottom: 20px; }
  .delete-modal .modal-task-name {
    display: inline-block;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 4px 10px;
    margin-top: 8px;
    font-size: 12px;
    color: var(--text);
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .delete-modal .modal-actions {
    display: flex;
    gap: 10px;
    justify-content: center;
  }

  /* ── Timeline view ── */
  .timeline-container {
    overflow-x: auto;
  }
  .timeline-header-row {
    display: flex;
    border-bottom: 1px solid var(--border);
    margin-bottom: 8px;
    padding-bottom: 6px;
  }
  .timeline-label-col {
    min-width: 200px;
    flex-shrink: 0;
    font-size: 10px;
    color: var(--text-dim);
    text-transform: uppercase;
    letter-spacing: 0.5px;
    padding: 4px 8px;
  }
  .timeline-dates {
    display: flex;
    flex: 1;
    position: relative;
  }
  .timeline-date-mark {
    flex: 1;
    font-size: 10px;
    color: var(--text-dim);
    text-align: center;
    border-left: 1px solid var(--border);
    padding: 4px 2px;
  }
  .timeline-date-mark.today {
    color: var(--cyan);
    font-weight: bold;
    border-left-color: var(--cyan);
  }
  .timeline-row {
    display: flex;
    align-items: center;
    padding: 4px 0;
    min-height: 32px;
  }
  .timeline-issue-label {
    min-width: 200px;
    flex-shrink: 0;
    padding: 4px 8px;
    font-size: 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .timeline-issue-key {
    color: var(--cyan);
    font-weight: bold;
    margin-right: 6px;
    font-size: 11px;
  }
  .timeline-bar-area {
    flex: 1;
    position: relative;
    height: 24px;
  }
  .timeline-bar {
    position: absolute;
    height: 20px;
    border-radius: 4px;
    top: 2px;
    font-size: 10px;
    display: flex;
    align-items: center;
    padding: 0 6px;
    color: var(--bg);
    font-weight: bold;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 4px;
  }
  .timeline-bar.bar-todo { background: var(--blue); opacity: 0.7; }
  .timeline-bar.bar-inprogress { background: var(--yellow); }
  .timeline-bar.bar-done { background: var(--green); opacity: 0.6; }
  .timeline-bar.bar-overdue { background: var(--red); }

  .timeline-no-dates {
    text-align: center;
    padding: 40px;
    color: var(--text-dim);
  }

  /* ── Create issue modal ── */
  .create-modal .modal { max-width: 520px; }

  /* ── Settings ── */
  .settings-page { max-width: 500px; margin: 0 auto; }
  .settings-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 24px;
    margin-bottom: 16px;
  }
  .settings-card h3 {
    font-size: 14px;
    margin-bottom: 16px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border);
  }
  .connection-status {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 10px 14px;
    border-radius: 6px;
    font-size: 12px;
    margin-bottom: 16px;
  }
  .connection-status.connected {
    background: #3fb95015;
    border: 1px solid #3fb95033;
    color: var(--green);
  }

  /* ── Toast ── */
  .toast {
    position: fixed;
    bottom: 20px;
    left: 50%;
    transform: translateX(-50%) translateY(80px);
    background: var(--surface);
    border: 1px solid var(--cyan);
    color: var(--cyan);
    padding: 10px 20px;
    border-radius: 8px;
    font-family: inherit;
    font-size: 13px;
    opacity: 0;
    transition: all 0.3s ease;
    pointer-events: none;
    z-index: 300;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
  .toast.error { border-color: var(--red); color: var(--red); }

  /* ── Empty ── */
  .empty-state {
    text-align: center;
    padding: 60px 20px;
    color: var(--text-dim);
  }
  .empty-state pre {
    font-size: 11px;
    line-height: 1.3;
    margin-bottom: 12px;
    color: var(--border);
  }

  /* ── Loading ── */
  .loading {
    text-align: center;
    padding: 40px;
    color: var(--text-dim);
  }
  @keyframes blink { 50% { opacity: 0.3; } }
  .loading-dots span {
    animation: blink 1.2s infinite;
    font-size: 18px;
  }
  .loading-dots span:nth-child(2) { animation-delay: 0.2s; }
  .loading-dots span:nth-child(3) { animation-delay: 0.4s; }

  /* ── Pagination ── */
  .pagination {
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 12px;
    margin-top: 16px;
    font-size: 12px;
    color: var(--text-dim);
  }

  /* ── Responsive ── */
  @media (max-width: 800px) {
    .issue-row {
      grid-template-columns: 70px 1fr 80px;
    }
    .issue-row .issue-type,
    .issue-row .issue-assignee,
    .issue-row .issue-due { display: none; }
    .issue-list-header {
      grid-template-columns: 70px 1fr 80px;
    }
    .issue-list-header span:nth-child(n+4) { display: none; }
    .detail-meta { grid-template-columns: 1fr; }
  }
</style>
</head>
<body>

<!-- ═══════ Setup Page ═══════ -->
<div id="setup-page" class="setup-page" style="display:none">
  <pre class="setup-logo">
  _____         _    ______
 |_   _|_ _ ___| | _|  ____|__  _ __ __ _  ___
   | |/ _` / __| |/ / |__ / _ \| '__/ _` |/ _ \
   | | (_| \__ \   &lt;|  __| (_) | | | (_| |  __/
   |_|\__,_|___/_|\_\_|  \___/|_|  \__, |\___|
                                    |___/
  </pre>
  <div class="setup-subtitle">connect to your JIRA instance</div>
  <div class="setup-card">
    <h2>&gt; jira.connect()</h2>
    <div class="setup-error" id="setup-error"></div>
    <form id="setup-form">
      <div class="form-group">
        <label class="form-label">Site URL</label>
        <input type="text" id="cfg-site" placeholder="https://yourteam.atlassian.net">
      </div>
      <div class="form-group">
        <label class="form-label">Email</label>
        <input type="email" id="cfg-email" placeholder="you@company.com">
      </div>
      <div class="form-group">
        <label class="form-label">API Token</label>
        <input type="password" id="cfg-token" placeholder="paste your JIRA API token">
      </div>
      <button type="submit" class="btn btn-primary" style="width:100%; padding:10px; font-size:14px;">
        Connect
      </button>
    </form>
    <div class="setup-help">
      Generate an API token at<br>
      <a href="https://id.atlassian.com/manage-profile/security/api-tokens" target="_blank">
        Atlassian Account &gt; Security &gt; API Tokens
      </a>
    </div>
  </div>
</div>

<!-- ═══════ Main App ═══════ -->
<div id="app" style="display:none">
  <!-- Top bar -->
  <div class="topbar">
    <div class="topbar-brand">&gt; TaskForge<span style="color:var(--text-dim)">_JIRA</span></div>
    <div class="topbar-right">
      <span class="topbar-user" id="topbar-user"></span>
      <button class="theme-toggle" id="theme-toggle">&#9790;</button>
    </div>
  </div>

  <!-- Tabs -->
  <div class="tabs">
    <button class="tab active" data-tab="board">Board</button>
    <button class="tab" data-tab="timeline">Timeline</button>
    <button class="tab" data-tab="settings">Settings</button>
  </div>

  <!-- ── Board Tab ── -->
  <div class="tab-content" id="tab-board">
    <div class="container">
      <div class="toolbar">
        <input type="text" class="toolbar-search" id="search-input"
               placeholder="Search issues... (enter JQL or text)">
        <select id="project-filter">
          <option value="">All projects</option>
        </select>
        <select id="type-filter">
          <option value="">All types</option>
          <option value="Bug">Bug</option>
          <option value="Task">Task</option>
          <option value="Story">Story</option>
          <option value="Epic">Epic</option>
          <option value="Sub-task">Sub-task</option>
        </select>
        <button class="btn btn-primary" id="create-btn">+ New Issue</button>
      </div>

      <div class="filter-pills" id="status-filters">
        <button class="pill active" data-status="">All</button>
        <button class="pill" data-status="To Do">To Do</button>
        <button class="pill" data-status="In Progress">In Progress</button>
        <button class="pill" data-status="Done">Done</button>
      </div>

      <div style="height: 12px;"></div>

      <div class="stats-bar" id="stats-bar"></div>

      <div class="issue-list-header">
        <span>Key</span>
        <span>Summary</span>
        <span>Status</span>
        <span>Type</span>
        <span>Priority</span>
        <span>Assignee</span>
      </div>

      <div class="issue-list" id="issue-list">
        <div class="loading">
          <div class="loading-dots"><span>.</span><span>.</span><span>.</span></div>
          loading issues
        </div>
      </div>

      <div class="pagination" id="pagination" style="display:none"></div>
    </div>
  </div>

  <!-- ── Timeline Tab ── -->
  <div class="tab-content" id="tab-timeline" style="display:none">
    <div class="container">
      <div class="toolbar">
        <select id="timeline-project-filter">
          <option value="">All projects</option>
        </select>
        <select id="timeline-range">
          <option value="14">2 weeks</option>
          <option value="30" selected>1 month</option>
          <option value="60">2 months</option>
          <option value="90">3 months</option>
        </select>
        <button class="btn" id="timeline-refresh">Refresh</button>
      </div>
      <div id="timeline-content">
        <div class="loading">
          <div class="loading-dots"><span>.</span><span>.</span><span>.</span></div>
          loading timeline
        </div>
      </div>
    </div>
  </div>

  <!-- ── Settings Tab ── -->
  <div class="tab-content" id="tab-settings" style="display:none">
    <div class="container">
      <div class="settings-page">
        <div class="settings-card">
          <h3>&gt; connection</h3>
          <div class="connection-status connected" id="settings-connection"></div>
          <button class="btn btn-danger" id="disconnect-btn">Disconnect</button>
        </div>
        <div class="settings-card">
          <h3>&gt; appearance</h3>
          <div class="form-group">
            <label class="form-label">Theme</label>
            <select id="settings-theme">
              <option value="dark">Dark</option>
              <option value="light">Light</option>
            </select>
          </div>
        </div>
      </div>
    </div>
  </div>
</div>

<!-- ═══════ Issue Detail Modal ═══════ -->
<div class="modal-overlay" id="detail-modal">
  <div class="modal">
    <div class="modal-header">
      <h2 id="detail-title"></h2>
      <button class="modal-close" id="detail-close">&times;</button>
    </div>
    <div class="detail-actions" id="detail-transitions"></div>
    <div class="detail-meta" id="detail-meta"></div>
    <div class="form-group">
      <label class="form-label">Description</label>
      <div class="detail-description" id="detail-description">No description</div>
    </div>
    <div style="margin-top:16px; display:flex; gap:8px; justify-content:flex-end;">
      <button class="btn btn-sm" id="detail-edit-btn">Edit</button>
      <button class="btn btn-sm btn-danger" id="detail-delete-btn">Delete</button>
    </div>
  </div>
</div>

<!-- ═══════ Create Issue Modal ═══════ -->
<div class="modal-overlay create-modal" id="create-modal">
  <div class="modal">
    <div class="modal-header">
      <h2>&gt; new_issue()</h2>
      <button class="modal-close" id="create-close">&times;</button>
    </div>
    <div class="setup-error" id="create-error"></div>
    <form id="create-form">
      <div class="form-group">
        <label class="form-label">Project</label>
        <select id="create-project" required></select>
      </div>
      <div class="form-group">
        <label class="form-label">Type</label>
        <select id="create-type" required>
          <option value="Task">Task</option>
          <option value="Bug">Bug</option>
          <option value="Story">Story</option>
        </select>
      </div>
      <div class="form-group">
        <label class="form-label">Summary</label>
        <input type="text" id="create-summary" placeholder="What needs to be done?" required>
      </div>
      <div class="form-group">
        <label class="form-label">Description</label>
        <textarea id="create-description" placeholder="Details (optional)"></textarea>
      </div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
        <div class="form-group">
          <label class="form-label">Priority</label>
          <select id="create-priority">
            <option value="">Default</option>
            <option value="Highest">Highest</option>
            <option value="High">High</option>
            <option value="Medium">Medium</option>
            <option value="Low">Low</option>
            <option value="Lowest">Lowest</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Due Date</label>
          <input type="date" id="create-duedate">
        </div>
      </div>
      <div style="display:flex; gap:8px; justify-content:flex-end; margin-top:8px;">
        <button type="button" class="btn" id="create-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">Create Issue</button>
      </div>
    </form>
  </div>
</div>

<!-- ═══════ Edit Issue Modal ═══════ -->
<div class="modal-overlay" id="edit-modal">
  <div class="modal">
    <div class="modal-header">
      <h2>&gt; edit_issue(<span id="edit-key"></span>)</h2>
      <button class="modal-close" id="edit-close">&times;</button>
    </div>
    <div class="setup-error" id="edit-error"></div>
    <form id="edit-form">
      <div class="form-group">
        <label class="form-label">Summary</label>
        <input type="text" id="edit-summary" required>
      </div>
      <div class="form-group">
        <label class="form-label">Description</label>
        <textarea id="edit-description"></textarea>
      </div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
        <div class="form-group">
          <label class="form-label">Priority</label>
          <select id="edit-priority">
            <option value="">Default</option>
            <option value="Highest">Highest</option>
            <option value="High">High</option>
            <option value="Medium">Medium</option>
            <option value="Low">Low</option>
            <option value="Lowest">Lowest</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Due Date</label>
          <input type="date" id="edit-duedate">
        </div>
      </div>
      <div style="display:flex; gap:8px; justify-content:flex-end; margin-top:8px;">
        <button type="button" class="btn" id="edit-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">Save</button>
      </div>
    </form>
  </div>
</div>

<!-- ═══════ Delete Confirm Modal ═══════ -->
<div class="modal-overlay delete-modal" id="delete-modal">
  <div class="modal">
    <div class="modal-icon">&gt; rm -rf</div>
    <div class="modal-title">Delete this issue?</div>
    <div class="modal-body">
      This will permanently delete the issue from JIRA.
      <div class="modal-task-name" id="delete-issue-name"></div>
    </div>
    <div class="modal-actions">
      <button class="btn" id="delete-cancel">Cancel</button>
      <button class="btn btn-primary" style="background:var(--red);border-color:var(--red);" id="delete-confirm">Delete</button>
    </div>
  </div>
</div>

<!-- ═══════ Toast ═══════ -->
<div class="toast" id="toast"></div>

<script>
// ═══════════════════════════════════════════════════════════════════════════
//  TaskForge JIRA — Frontend
// ═══════════════════════════════════════════════════════════════════════════

const $ = id => document.getElementById(id);

let currentIssues = [];
let currentTotal = 0;
let currentStartAt = 0;
let currentProject = '';
let currentType = '';
let currentStatus = '';
let currentSearch = '';
let currentDetailKey = null;

// ─── Toast ───
let toastTimer;
function toast(msg, isError = false) {
  const el = $('toast');
  el.textContent = msg;
  el.className = 'toast show' + (isError ? ' error' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.className = 'toast', 2500);
}

// ─── Theme ───
function setTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  $('theme-toggle').innerHTML = t === 'dark' ? '&#9790;' : '&#9728;';
  $('settings-theme').value = t;
  localStorage.setItem('taskforge-theme', t);
}

// ─── Modal helpers ───
function openModal(id) { $(id).classList.add('show'); }
function closeModal(id) { $(id).classList.remove('show'); }

// ─── Escape HTML ───
function esc(s) {
  if (!s) return '';
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
          .replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}

// ─── Status badge class ───
function statusClass(catKey) {
  if (catKey === 'done') return 'status-done';
  if (catKey === 'indeterminate') return 'status-indeterminate';
  if (catKey === 'new') return 'status-new';
  return 'status-undefined';
}

// ─── Date helpers ───
function fmtDate(iso) {
  if (!iso) return '-';
  return iso.substring(0, 10);
}
function isOverdue(duedate) {
  if (!duedate) return false;
  return new Date(duedate) < new Date(new Date().toDateString());
}

// ─── Extract text from ADF description ───
function adfToText(adf) {
  if (!adf || !adf.content) return '';
  let text = '';
  function walk(nodes) {
    for (const n of nodes) {
      if (n.type === 'text') text += n.text;
      else if (n.content) walk(n.content);
      if (n.type === 'paragraph' || n.type === 'heading' || n.type === 'bulletList') text += '\n';
    }
  }
  walk(adf.content);
  return text.trim();
}

// ═══════════════════════════════════════════════════════════════════════════
//  Init / Auth check
// ═══════════════════════════════════════════════════════════════════════════

async function init() {
  setTheme(localStorage.getItem('taskforge-theme') || 'dark');

  const res = await fetch('/api/config');
  const cfg = await res.json();

  if (cfg.configured) {
    showApp(cfg);
  } else {
    showSetup();
  }
}

function showSetup() {
  $('setup-page').style.display = '';
  $('app').style.display = 'none';
}

async function showApp(cfg) {
  $('setup-page').style.display = 'none';
  $('app').style.display = '';
  $('topbar-user').textContent = cfg.email || '';
  $('settings-connection').textContent = '● Connected as ' + (cfg.email || '');

  await loadProjects();
  loadIssues();
}

// ═══════════════════════════════════════════════════════════════════════════
//  Setup form
// ═══════════════════════════════════════════════════════════════════════════

$('setup-form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('setup-error');
  err.style.display = 'none';

  const body = {
    site_url: $('cfg-site').value,
    email: $('cfg-email').value,
    api_token: $('cfg-token').value,
  };

  const res = await fetch('/api/config', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify(body),
  });
  const data = await res.json();

  if (!res.ok) {
    err.textContent = data.error;
    err.style.display = '';
    return;
  }

  toast('Connected as ' + data.display_name);
  showApp({email: body.email});
});

// ═══════════════════════════════════════════════════════════════════════════
//  Tabs
// ═══════════════════════════════════════════════════════════════════════════

document.querySelectorAll('.tab').forEach(tab => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(c => c.style.display = 'none');
    tab.classList.add('active');
    $('tab-' + tab.dataset.tab).style.display = '';

    if (tab.dataset.tab === 'timeline') loadTimeline();
  });
});

// ═══════════════════════════════════════════════════════════════════════════
//  Projects
// ═══════════════════════════════════════════════════════════════════════════

async function loadProjects() {
  try {
    const res = await fetch('/api/projects');
    const projects = await res.json();
    if (Array.isArray(projects)) {
      const options = '<option value="">All projects</option>' +
        projects.map(p => `<option value="${esc(p.key)}">${esc(p.key)} - ${esc(p.name)}</option>`).join('');
      $('project-filter').innerHTML = options;
      $('timeline-project-filter').innerHTML = options;
      $('create-project').innerHTML = projects.map(p =>
        `<option value="${esc(p.key)}">${esc(p.key)} - ${esc(p.name)}</option>`
      ).join('');
    }
  } catch(e) {
    console.error('Failed to load projects', e);
  }
}

// ═══════════════════════════════════════════════════════════════════════════
//  Issues
// ═══════════════════════════════════════════════════════════════════════════

function buildJQL() {
  const parts = [];
  if (currentProject) parts.push(`project = "${currentProject}"`);
  if (currentType) parts.push(`issuetype = "${currentType}"`);
  if (currentStatus) parts.push(`status = "${currentStatus}"`);

  // If search looks like JQL (contains =, ~, etc.), use it raw
  if (currentSearch) {
    if (/[=~<>]/.test(currentSearch) || /\b(AND|OR|ORDER)\b/i.test(currentSearch)) {
      parts.push(currentSearch);
    } else {
      parts.push(`summary ~ "${currentSearch}"`);
    }
  }

  if (!currentSearch || !/ORDER/i.test(currentSearch)) {
    parts.push('ORDER BY updated DESC');
  }

  return parts.join(' AND ');
}

async function loadIssues(startAt = 0) {
  $('issue-list').innerHTML = '<div class="loading"><div class="loading-dots"><span>.</span><span>.</span><span>.</span></div>loading issues</div>';

  try {
    const jql = buildJQL();
    const res = await fetch(`/api/issues?jql=${encodeURIComponent(jql)}&startAt=${startAt}&maxResults=30`);
    const data = await res.json();

    if (!res.ok) {
      $('issue-list').innerHTML = `<div class="empty-state">Error: ${esc(data.error)}</div>`;
      return;
    }

    currentIssues = data.issues;
    currentTotal = data.total;
    currentStartAt = data.startAt;
    renderIssues();
  } catch(e) {
    $('issue-list').innerHTML = `<div class="empty-state">Failed to load: ${esc(e.message)}</div>`;
  }
}

function renderIssues() {
  const list = $('issue-list');

  if (currentIssues.length === 0) {
    list.innerHTML = `
      <div class="empty-state">
        <pre>
     .--------.
    / .------. \\
   / /        \\ \\
   | |  EMPTY | |
   \\ \\        / /
    \\ '------' /
     '--------'</pre>
        No issues found.
      </div>`;
    $('pagination').style.display = 'none';
    $('stats-bar').innerHTML = '';
    return;
  }

  // Stats
  const todo = currentIssues.filter(i => i.statusCategory === 'new').length;
  const inprog = currentIssues.filter(i => i.statusCategory === 'indeterminate').length;
  const done = currentIssues.filter(i => i.statusCategory === 'done').length;
  $('stats-bar').innerHTML = `
    <span class="stat">Showing ${currentStartAt + 1}-${currentStartAt + currentIssues.length} of ${currentTotal}</span>
    <span class="stat"><span class="stat-dot" style="background:var(--blue)"></span> ${todo} to do</span>
    <span class="stat"><span class="stat-dot" style="background:var(--yellow)"></span> ${inprog} in progress</span>
    <span class="stat"><span class="stat-dot" style="background:var(--green)"></span> ${done} done</span>
  `;

  list.innerHTML = currentIssues.map(i => `
    <div class="issue-row" onclick="openIssue('${esc(i.key)}')">
      <span class="issue-key">${esc(i.key)}</span>
      <span class="issue-summary">${esc(i.summary)}</span>
      <span class="status-badge ${statusClass(i.statusCategory)}">${esc(i.status)}</span>
      <span class="issue-type">
        ${i.issuetypeIcon ? `<img src="${esc(i.issuetypeIcon)}" alt="">` : ''}
        ${esc(i.issuetype)}
      </span>
      <span class="priority-text">
        ${i.priorityIcon ? `<img src="${esc(i.priorityIcon)}" alt="">` : ''}
        ${esc(i.priority)}
      </span>
      <span class="issue-assignee">${esc(i.assignee)}</span>
    </div>
  `).join('');

  // Pagination
  const pg = $('pagination');
  if (currentTotal > 30) {
    const page = Math.floor(currentStartAt / 30) + 1;
    const totalPages = Math.ceil(currentTotal / 30);
    pg.innerHTML = `
      <button class="btn btn-sm" ${currentStartAt === 0 ? 'disabled' : ''} onclick="loadIssues(${currentStartAt - 30})">&lt; Prev</button>
      <span>Page ${page} / ${totalPages}</span>
      <button class="btn btn-sm" ${currentStartAt + 30 >= currentTotal ? 'disabled' : ''} onclick="loadIssues(${currentStartAt + 30})">Next &gt;</button>
    `;
    pg.style.display = '';
  } else {
    pg.style.display = 'none';
  }
}

// ─── Filters ───

$('project-filter').addEventListener('change', e => {
  currentProject = e.target.value;
  loadIssues();
});

$('type-filter').addEventListener('change', e => {
  currentType = e.target.value;
  loadIssues();
});

document.querySelectorAll('#status-filters .pill').forEach(p => {
  p.addEventListener('click', () => {
    document.querySelectorAll('#status-filters .pill').forEach(x => x.classList.remove('active'));
    p.classList.add('active');
    currentStatus = p.dataset.status;
    loadIssues();
  });
});

let searchTimer;
$('search-input').addEventListener('input', e => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    currentSearch = e.target.value.trim();
    loadIssues();
  }, 500);
});

// ═══════════════════════════════════════════════════════════════════════════
//  Issue Detail
// ═══════════════════════════════════════════════════════════════════════════

async function openIssue(key) {
  currentDetailKey = key;
  $('detail-title').textContent = key + ' — loading...';
  $('detail-meta').innerHTML = '';
  $('detail-description').textContent = '';
  $('detail-transitions').innerHTML = '';
  openModal('detail-modal');

  try {
    const [issueRes, transRes] = await Promise.all([
      fetch(`/api/issues/${key}`),
      fetch(`/api/issues/${key}/transitions`),
    ]);
    const issue = await issueRes.json();
    const transitions = await transRes.json();
    const f = issue.fields;

    $('detail-title').innerHTML = `<span style="color:var(--cyan)">${esc(key)}</span> ${esc(f.summary)}`;

    const desc = adfToText(f.description);
    $('detail-description').textContent = desc || 'No description';

    $('detail-meta').innerHTML = `
      <div class="detail-field">
        <div class="detail-field-label">Status</div>
        <span class="status-badge ${statusClass(f.status?.statusCategory?.key)}">${esc(f.status?.name)}</span>
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Type</div>
        ${esc(f.issuetype?.name)}
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Priority</div>
        ${esc(f.priority?.name || 'None')}
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Assignee</div>
        ${esc(f.assignee?.displayName || 'Unassigned')}
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Reporter</div>
        ${esc(f.reporter?.displayName || '-')}
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Due Date</div>
        <span class="${f.duedate && isOverdue(f.duedate) ? 'issue-due overdue' : ''}">${fmtDate(f.duedate)}</span>
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Labels</div>
        ${(f.labels || []).map(l => `<span style="color:var(--magenta)">${esc(l)}</span>`).join(', ') || '-'}
      </div>
      <div class="detail-field">
        <div class="detail-field-label">Updated</div>
        ${fmtDate(f.updated)}
      </div>
    `;

    // Transitions
    if (Array.isArray(transitions) && transitions.length > 0) {
      $('detail-transitions').innerHTML =
        '<span style="font-size:11px;color:var(--text-dim);margin-right:6px;">Move to:</span>' +
        transitions.map(t =>
          `<button class="transition-btn" onclick="doTransition('${esc(key)}','${t.id}','${esc(t.name)}')">${esc(t.name)}</button>`
        ).join('');
    }
  } catch(e) {
    $('detail-title').textContent = key + ' — failed to load';
  }
}

async function doTransition(key, transitionId, name) {
  try {
    await fetch(`/api/issues/${key}/transitions`, {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({transitionId}),
    });
    toast(`${key} moved to ${name}`);
    closeModal('detail-modal');
    loadIssues(currentStartAt);
  } catch(e) {
    toast('Transition failed', true);
  }
}

$('detail-close').addEventListener('click', () => closeModal('detail-modal'));
$('detail-modal').addEventListener('click', e => { if (e.target === $('detail-modal')) closeModal('detail-modal'); });

// ─── Edit from detail ───
$('detail-edit-btn').addEventListener('click', () => {
  if (!currentDetailKey) return;
  closeModal('detail-modal');
  openEditModal(currentDetailKey);
});

// ─── Delete from detail ───
$('detail-delete-btn').addEventListener('click', () => {
  if (!currentDetailKey) return;
  const issue = currentIssues.find(i => i.key === currentDetailKey);
  closeModal('detail-modal');
  $('delete-issue-name').textContent = currentDetailKey + (issue ? ' — ' + issue.summary : '');
  openModal('delete-modal');
});

// ═══════════════════════════════════════════════════════════════════════════
//  Create Issue
// ═══════════════════════════════════════════════════════════════════════════

$('create-btn').addEventListener('click', () => {
  $('create-form').reset();
  $('create-error').style.display = 'none';
  // Pre-select current project filter if set
  if (currentProject) $('create-project').value = currentProject;
  openModal('create-modal');
  setTimeout(() => $('create-summary').focus(), 100);
});

$('create-close').addEventListener('click', () => closeModal('create-modal'));
$('create-cancel').addEventListener('click', () => closeModal('create-modal'));
$('create-modal').addEventListener('click', e => { if (e.target === $('create-modal')) closeModal('create-modal'); });

$('create-form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('create-error');
  err.style.display = 'none';

  const body = {
    project: $('create-project').value,
    issuetype: $('create-type').value,
    summary: $('create-summary').value,
    description: $('create-description').value || '',
    priority: $('create-priority').value || '',
    duedate: $('create-duedate').value || '',
  };

  try {
    const res = await fetch('/api/issues', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(body),
    });
    const data = await res.json();

    if (!res.ok) {
      const detail = data.detail ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : data.error;
      err.textContent = detail;
      err.style.display = '';
      return;
    }

    toast(`Created ${data.key}`);
    closeModal('create-modal');
    loadIssues();
  } catch(e) {
    err.textContent = e.message;
    err.style.display = '';
  }
});

// ═══════════════════════════════════════════════════════════════════════════
//  Edit Issue
// ═══════════════════════════════════════════════════════════════════════════

async function openEditModal(key) {
  $('edit-key').textContent = key;
  $('edit-error').style.display = 'none';
  $('edit-form').dataset.key = key;

  try {
    const res = await fetch(`/api/issues/${key}`);
    const issue = await res.json();
    const f = issue.fields;
    $('edit-summary').value = f.summary || '';
    $('edit-description').value = adfToText(f.description);
    $('edit-priority').value = f.priority?.name || '';
    $('edit-duedate').value = f.duedate || '';
    openModal('edit-modal');
    setTimeout(() => $('edit-summary').focus(), 100);
  } catch(e) {
    toast('Failed to load issue', true);
  }
}

$('edit-close').addEventListener('click', () => closeModal('edit-modal'));
$('edit-cancel').addEventListener('click', () => closeModal('edit-modal'));
$('edit-modal').addEventListener('click', e => { if (e.target === $('edit-modal')) closeModal('edit-modal'); });

$('edit-form').addEventListener('submit', async e => {
  e.preventDefault();
  const key = $('edit-form').dataset.key;
  const err = $('edit-error');
  err.style.display = 'none';

  const body = {
    summary: $('edit-summary').value,
    description: $('edit-description').value,
    duedate: $('edit-duedate').value || null,
  };
  if ($('edit-priority').value) body.priority = $('edit-priority').value;

  try {
    const res = await fetch(`/api/issues/${key}`, {
      method: 'PUT',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const data = await res.json();
      err.textContent = data.error || 'Update failed';
      err.style.display = '';
      return;
    }
    toast(`Updated ${key}`);
    closeModal('edit-modal');
    loadIssues(currentStartAt);
  } catch(e) {
    err.textContent = e.message;
    err.style.display = '';
  }
});

// ═══════════════════════════════════════════════════════════════════════════
//  Delete Issue
// ═══════════════════════════════════════════════════════════════════════════

$('delete-cancel').addEventListener('click', () => closeModal('delete-modal'));
$('delete-modal').addEventListener('click', e => { if (e.target === $('delete-modal')) closeModal('delete-modal'); });

$('delete-confirm').addEventListener('click', async () => {
  if (!currentDetailKey) return;
  try {
    await fetch(`/api/issues/${currentDetailKey}`, {method: 'DELETE'});
    toast(`Deleted ${currentDetailKey}`);
    closeModal('delete-modal');
    currentDetailKey = null;
    loadIssues(currentStartAt);
  } catch(e) {
    toast('Delete failed', true);
  }
});

// ═══════════════════════════════════════════════════════════════════════════
//  Timeline
// ═══════════════════════════════════════════════════════════════════════════

async function loadTimeline() {
  const content = $('timeline-content');
  content.innerHTML = '<div class="loading"><div class="loading-dots"><span>.</span><span>.</span><span>.</span></div>loading timeline</div>';

  const proj = $('timeline-project-filter').value;
  const rangeDays = parseInt($('timeline-range').value);

  let jql = 'duedate IS NOT EMPTY';
  if (proj) jql += ` AND project = "${proj}"`;
  jql += ' ORDER BY duedate ASC';

  try {
    const res = await fetch(`/api/issues?jql=${encodeURIComponent(jql)}&maxResults=50`);
    const data = await res.json();

    if (!res.ok || !data.issues || data.issues.length === 0) {
      content.innerHTML = '<div class="timeline-no-dates">No issues with due dates found.</div>';
      return;
    }

    renderTimeline(data.issues, rangeDays);
  } catch(e) {
    content.innerHTML = `<div class="empty-state">Error: ${esc(e.message)}</div>`;
  }
}

function renderTimeline(issues, rangeDays) {
  const content = $('timeline-content');
  const today = new Date();
  today.setHours(0,0,0,0);

  const startDate = new Date(today);
  startDate.setDate(startDate.getDate() - 3); // show a few days before today
  const endDate = new Date(today);
  endDate.setDate(endDate.getDate() + rangeDays);

  const totalDays = Math.ceil((endDate - startDate) / 86400000);

  // Generate date marks (show every N days based on range)
  const markInterval = rangeDays <= 14 ? 1 : rangeDays <= 30 ? 2 : rangeDays <= 60 ? 5 : 7;
  let dateMarks = [];
  for (let i = 0; i <= totalDays; i += markInterval) {
    const d = new Date(startDate);
    d.setDate(d.getDate() + i);
    const isToday = d.getTime() === today.getTime();
    dateMarks.push({date: d, label: `${d.getMonth()+1}/${d.getDate()}`, isToday});
  }

  let html = '<div class="timeline-container">';

  // Header
  html += '<div class="timeline-header-row">';
  html += '<div class="timeline-label-col">Issue</div>';
  html += '<div class="timeline-dates">';
  dateMarks.forEach(m => {
    html += `<div class="timeline-date-mark ${m.isToday ? 'today' : ''}">${m.label}</div>`;
  });
  html += '</div></div>';

  // Rows
  issues.forEach(issue => {
    const due = new Date(issue.duedate);
    due.setHours(0,0,0,0);

    // Bar: from created (or start of range) to due date
    const created = new Date(issue.created);
    created.setHours(0,0,0,0);
    const barStart = Math.max(0, (Math.max(created, startDate) - startDate) / 86400000);
    const barEnd = Math.max(barStart + 1, (due - startDate) / 86400000);

    const leftPct = (barStart / totalDays * 100).toFixed(2);
    const widthPct = Math.max(1, ((barEnd - barStart) / totalDays * 100)).toFixed(2);

    let barClass = 'bar-todo';
    if (issue.statusCategory === 'done') barClass = 'bar-done';
    else if (issue.statusCategory === 'indeterminate') barClass = 'bar-inprogress';
    else if (isOverdue(issue.duedate) && issue.statusCategory !== 'done') barClass = 'bar-overdue';

    html += `<div class="timeline-row" onclick="openIssue('${esc(issue.key)}')">`;
    html += `<div class="timeline-issue-label">
      <span class="timeline-issue-key">${esc(issue.key)}</span>
      ${esc(issue.summary)}
    </div>`;
    html += `<div class="timeline-bar-area">
      <div class="timeline-bar ${barClass}" style="left:${leftPct}%;width:${widthPct}%">
        ${esc(issue.status)}
      </div>
    </div>`;
    html += '</div>';
  });

  html += '</div>';
  content.innerHTML = html;
}

$('timeline-project-filter').addEventListener('change', loadTimeline);
$('timeline-range').addEventListener('change', loadTimeline);
$('timeline-refresh').addEventListener('click', loadTimeline);

// ═══════════════════════════════════════════════════════════════════════════
//  Settings
// ═══════════════════════════════════════════════════════════════════════════

$('settings-theme').addEventListener('change', e => setTheme(e.target.value));
$('theme-toggle').addEventListener('click', () => {
  const current = document.documentElement.getAttribute('data-theme') || 'dark';
  setTheme(current === 'dark' ? 'light' : 'dark');
});

$('disconnect-btn').addEventListener('click', async () => {
  await fetch('/api/config/disconnect', {method: 'POST'});
  toast('Disconnected');
  showSetup();
});

// ═══════════════════════════════════════════════════════════════════════════
//  Keyboard shortcuts
// ═══════════════════════════════════════════════════════════════════════════

document.addEventListener('keydown', e => {
  // Close any open modal on Escape
  if (e.key === 'Escape') {
    document.querySelectorAll('.modal-overlay.show').forEach(m => m.classList.remove('show'));
    return;
  }
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA') return;
  if (e.key === '/') { e.preventDefault(); $('search-input').focus(); }
  if (e.key === 'c') { e.preventDefault(); $('create-btn').click(); }
  if (e.key === 'r') { e.preventDefault(); loadIssues(currentStartAt); }
});

// ═══════════════════════════════════════════════════════════════════════════
//  Boot
// ═══════════════════════════════════════════════════════════════════════════

init();
</script>

</body>
</html>
"""

if __name__ == "__main__":
    print()
    print("  TaskForge JIRA")
    print("  ─────────────────────────")
    print("  http://localhost:5050")
    print("  Press Ctrl+C to stop")
    print()
    app.run(host="127.0.0.1", port=5050, debug=True)

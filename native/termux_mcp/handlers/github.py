import re
from typing import TYPE_CHECKING

from ..shell import execute_streaming
from ..utils import shell_quote, require_int, json_response

if TYPE_CHECKING:
    from http.server import BaseHTTPRequestHandler

ISSUE_STATES = ("open", "closed", "all")
REPO_VISIBILITIES = ("public", "private", "internal")
WORKFLOW_ACTIONS = ("list", "runs", "view", "logs", "dispatch", "rerun", "cancel")
INPUT_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _repo_flag(repo: str) -> str:
    repo = (repo or "").strip()
    return f" --repo {shell_quote(repo)}" if repo else ""


def _require_confirmation(handler: "BaseHTTPRequestHandler", data: dict, action: str) -> bool:
    if data.get("confirmed") is True:
        return True
    json_response(handler, 409, {
        "error": f"Confirmation required for GitHub action: {action}",
        "requires_confirmation": True,
        "action": action,
    })
    return False


def handle_github_status(handler: "BaseHTTPRequestHandler", _data: dict) -> None:
    cmd = (
        'echo "GitHub authentication:"; '
        'gh auth status 2>&1; '
        'echo "---"; '
        'echo "Active account:"; '
        'gh api user --jq \'{login:.login,name:.name,url:.html_url}\' 2>&1; '
        'echo "---"; '
        'echo "API quota:"; '
        'gh api rate_limit --jq \'{core:.resources.core,graphql:.resources.graphql}\' 2>&1'
    )
    execute_streaming(handler, cmd)


def handle_github_repo(handler: "BaseHTTPRequestHandler", data: dict) -> None:
    action = (data.get("action") or "list").strip()
    repo = (data.get("repo") or "").strip()
    limit = require_int(data.get("limit", 20), minimum=1, maximum=100)

    if action == "list":
        owner = (data.get("owner") or "").strip()
        owner_arg = f" {shell_quote(owner)}" if owner and owner != "@me" else ""
        cmd = (
            f'gh repo list{owner_arg} --limit {limit} '
            '--json nameWithOwner,description,visibility,isPrivate,isFork,updatedAt,url '
            "--jq '.[] | {name:.nameWithOwner,visibility:.visibility,fork:.isFork,updatedAt:.updatedAt,url:.url,description:.description}' "
            '2>&1'
        )
    elif action == "view":
        target = f" {shell_quote(repo)}" if repo else ""
        cmd = (
            f'gh repo view{target} '
            '--json nameWithOwner,description,visibility,isPrivate,isFork,defaultBranchRef,owner,url,homepageUrl,stargazerCount,forkCount '
            "--jq '{name:.nameWithOwner,description:.description,visibility:.visibility,defaultBranch:.defaultBranchRef.name,owner:.owner.login,url:.url,homepage:.homepageUrl,stars:.stargazerCount,forks:.forkCount,isFork:.isFork}' "
            '2>&1'
        )
    elif action == "clone":
        if not repo:
            json_response(handler, 400, {"error": "repo is required for clone"})
            return
        directory = (data.get("directory") or "").strip()
        dest = f" {shell_quote(directory)}" if directory else ""
        cmd = f'gh repo clone {shell_quote(repo)}{dest} 2>&1'
    elif action == "create":
        name = (data.get("name") or repo).strip()
        if not name:
            json_response(handler, 400, {"error": "name or repo is required for create"})
            return
        if not _require_confirmation(handler, data, "repo.create"):
            return
        visibility = (data.get("visibility") or "private").strip()
        if visibility not in REPO_VISIBILITIES:
            json_response(handler, 400, {"error": f"visibility must be one of: {', '.join(REPO_VISIBILITIES)}"})
            return
        description = (data.get("description") or "").strip()
        flags = f" --{visibility}"
        if description:
            flags += f" --description {shell_quote(description)}"
        source = (data.get("source") or "").strip()
        if source:
            flags += f" --source {shell_quote(source)}"
            if data.get("push") is True:
                flags += " --push"
        cmd = f'gh repo create {shell_quote(name)}{flags} 2>&1'
    elif action == "fork":
        if not repo:
            json_response(handler, 400, {"error": "repo is required for fork"})
            return
        if not _require_confirmation(handler, data, "repo.fork"):
            return
        cmd = f'gh repo fork {shell_quote(repo)} --clone=false 2>&1'
    else:
        json_response(handler, 400, {"error": "action must be one of: list, view, clone, create, fork"})
        return

    execute_streaming(handler, cmd)


def handle_github_issue(handler: "BaseHTTPRequestHandler", data: dict) -> None:
    action = (data.get("action") or "list").strip()
    repo_flag = _repo_flag(data.get("repo", ""))
    number = (str(data.get("number", ""))).strip()

    if action == "list":
        state = (data.get("state") or "open").strip()
        if state not in ISSUE_STATES:
            json_response(handler, 400, {"error": f"state must be one of: {', '.join(ISSUE_STATES)}"})
            return
        limit = require_int(data.get("limit", 20), minimum=1, maximum=100)
        cmd = f'gh issue list --state {state} --limit {limit}{repo_flag} 2>&1'
    elif action == "view":
        if not number:
            json_response(handler, 400, {"error": "issue number required"})
            return
        try:
            number = require_int(number, minimum=1)
        except ValueError:
            json_response(handler, 400, {"error": "valid issue number required"})
            return
        cmd = f'gh issue view {number}{repo_flag} 2>&1'
    elif action == "create":
        title = (data.get("title") or "").strip()
        if not title:
            json_response(handler, 400, {"error": "title is required for create"})
            return
        if not _require_confirmation(handler, data, "issue.create"):
            return
        body = (data.get("body") or "").strip()
        cmd = f'gh issue create --title {shell_quote(title)} --body {shell_quote(body)}{repo_flag} 2>&1'
    elif action == "comment":
        if not number:
            json_response(handler, 400, {"error": "issue number required"})
            return
        body = (data.get("body") or "").strip()
        if not body:
            json_response(handler, 400, {"error": "body is required for comment"})
            return
        try:
            number = require_int(number, minimum=1)
        except ValueError:
            json_response(handler, 400, {"error": "valid issue number required"})
            return
        if not _require_confirmation(handler, data, "issue.comment"):
            return
        cmd = f'gh issue comment {number} --body {shell_quote(body)}{repo_flag} 2>&1'
    elif action in ("close", "reopen"):
        if not number:
            json_response(handler, 400, {"error": "issue number required"})
            return
        try:
            number = require_int(number, minimum=1)
        except ValueError:
            json_response(handler, 400, {"error": "valid issue number required"})
            return
        if not _require_confirmation(handler, data, f"issue.{action}"):
            return
        cmd = f'gh issue {action} {number}{repo_flag} 2>&1'
    else:
        json_response(handler, 400, {"error": "action must be one of: list, view, create, comment, close, reopen"})
        return

    execute_streaming(handler, cmd)


def handle_github_workflow(handler: "BaseHTTPRequestHandler", data: dict) -> None:
    action = (data.get("action") or "list").strip()
    if action not in WORKFLOW_ACTIONS:
        json_response(handler, 400, {"error": f"action must be one of: {', '.join(WORKFLOW_ACTIONS)}"})
        return

    repo_flag = _repo_flag(data.get("repo", ""))
    limit = require_int(data.get("limit", 20), minimum=1, maximum=100)

    if action == "list":
        cmd = f'gh workflow list --limit {limit}{repo_flag} 2>&1'
    elif action == "runs":
        workflow = (data.get("workflow") or "").strip()
        wf_flag = f" --workflow {shell_quote(workflow)}" if workflow else ""
        cmd = f'gh run list --limit {limit}{wf_flag}{repo_flag} 2>&1'
    elif action in ("view", "logs"):
        run_id = (str(data.get("run_id", ""))).strip()
        if not run_id:
            json_response(handler, 400, {"error": "run_id is required"})
            return
        try:
            run_id = require_int(run_id, minimum=1)
        except ValueError:
            json_response(handler, 400, {"error": "valid run_id required"})
            return
        log_flag = " --log" if action == "logs" else ""
        cmd = f'gh run view {run_id}{log_flag}{repo_flag} 2>&1'
    elif action == "dispatch":
        workflow = (data.get("workflow") or "").strip()
        if not workflow:
            json_response(handler, 400, {"error": "workflow is required for dispatch"})
            return
        if not _require_confirmation(handler, data, "workflow.dispatch"):
            return
        ref = (data.get("ref") or "").strip()
        flags = f" --ref {shell_quote(ref)}" if ref else ""
        inputs = data.get("inputs") or {}
        if not isinstance(inputs, dict):
            json_response(handler, 400, {"error": "inputs must be an object"})
            return
        for key, value in inputs.items():
            key = str(key)
            if not INPUT_KEY_RE.fullmatch(key):
                json_response(handler, 400, {"error": f"invalid workflow input key: {key}"})
                return
            flags += f" -f {shell_quote(key + '=' + str(value))}"
        cmd = f'gh workflow run {shell_quote(workflow)}{flags}{repo_flag} 2>&1'
    elif action in ("rerun", "cancel"):
        run_id = (str(data.get("run_id", ""))).strip()
        if not run_id:
            json_response(handler, 400, {"error": "run_id is required"})
            return
        try:
            run_id = require_int(run_id, minimum=1)
        except ValueError:
            json_response(handler, 400, {"error": "valid run_id required"})
            return
        if not _require_confirmation(handler, data, f"workflow.{action}"):
            return
        verb = "rerun" if action == "rerun" else "cancel"
        cmd = f'gh run {verb} {run_id}{repo_flag} 2>&1'
    else:
        json_response(handler, 400, {"error": "unsupported action"})
        return

    execute_streaming(handler, cmd)

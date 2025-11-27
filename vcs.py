#!/usr/bin/env python3
"""
vcs.py - Mini Git-like Version Control System (Python)

Features:
 - init
 - add <path> [<path> ...]
 - commit -m "message"
 - status
 - log
 - checkout <commit-id|branch>
 - diff <path>
 - branch [list] | create <name> | switch <name>
 - merge <branch>   (merge <branch> into current branch using three-way merge)
Safety:
 - Prevents checkout or merge if there are unstaged/uncommitted changes.
Storage layout (.myvcs):
 .myvcs/
   objects/        # blobs by sha1
   commits/        # commit json files keyed by id
   refs/heads/     # branch refs -> commit id
   HEAD            # contains "refs/heads/<branch>" or a commit id
   index.json      # staging area: path -> blob_hash
   config.json     # author name/email (optional)
"""

import os
import sys
import json
import hashlib
import shutil
from datetime import datetime

ROOT = os.getcwd()
VCS_DIR = os.path.join(ROOT, ".myvcs")
OBJECTS = os.path.join(VCS_DIR, "objects")
COMMITS = os.path.join(VCS_DIR, "commits")
REFS = os.path.join(VCS_DIR, "refs")
HEAD_FILE = os.path.join(VCS_DIR, "HEAD")
INDEX_FILE = os.path.join(VCS_DIR, "index.json")
CONFIG_FILE = os.path.join(VCS_DIR, "config.json")
REFS_HEADS = os.path.join(REFS, "heads")


# ---------- Utilities ----------
def ensure_repo_exists():
    if not os.path.isdir(VCS_DIR):
        die("Not a repository (run 'vcs.py init').")


def die(msg):
    print("Error:", msg)
    sys.exit(1)


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha1_file(path: str) -> str:
    with open(path, "rb") as f:
        return sha1_bytes(f.read())


def relativize(path: str) -> str:
    return os.path.relpath(os.path.abspath(path), ROOT)


def write_json(path, obj):
    with open(path, "w", encoding="utf8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def read_json(path):
    with open(path, "r", encoding="utf8") as f:
        return json.load(f)


def list_working_files():
    """Recursively list working files but skip .myvcs and common ignored dirs."""
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        # skip .myvcs and hidden directories commonly ignored
        rel = os.path.relpath(dirpath, ROOT)
        if rel == ".myvcs" or rel.startswith(".myvcs" + os.sep):
            continue
        if rel.startswith(".git") or rel.startswith("node_modules"):
            continue
        for fn in filenames:
            # skip the script itself if located in project
            path = os.path.join(dirpath, fn)
            # skip .myvcs contents
            if path.startswith(VCS_DIR + os.sep):
                continue
            out.append(os.path.relpath(path, ROOT))
    return sorted(out)


# ---------- Low-level object storage ----------
def store_blob(path: str) -> str:
    """Store file content as object blob (sha1) and return hash."""
    with open(path, "rb") as f:
        data = f.read()
    h = sha1_bytes(data)
    obj_path = os.path.join(OBJECTS, h)
    if not os.path.exists(obj_path):
        with open(obj_path, "wb") as of:
            of.write(data)
    return h


def read_blob(hash_hex: str) -> bytes:
    p = os.path.join(OBJECTS, hash_hex)
    if not os.path.exists(p):
        raise FileNotFoundError(f"object {hash_hex} not found")
    with open(p, "rb") as f:
        return f.read()


# ---------- Index (staging area) ----------
def load_index():
    if not os.path.exists(INDEX_FILE):
        return {}
    return read_json(INDEX_FILE)


def save_index(index):
    write_json(INDEX_FILE, index)


# ---------- HEAD and refs ----------
def init_head():
    # default branch master
    if not os.path.exists(REFS_HEADS):
        os.makedirs(REFS_HEADS, exist_ok=True)
    master_ref = os.path.join(REFS_HEADS, "master")
    if not os.path.exists(master_ref):
        open(master_ref, "w").close()
    with open(HEAD_FILE, "w") as f:
        f.write("refs/heads/master")


def read_HEAD():
    if not os.path.exists(HEAD_FILE):
        return None
    return open(HEAD_FILE, "r").read().strip()


def write_HEAD(value: str):
    with open(HEAD_FILE, "w") as f:
        f.write(value)


def resolve_HEAD_commit():
    """Return the commit id HEAD points to, or None."""
    head = read_HEAD()
    if not head:
        return None
    if head.startswith("refs/"):
        refpath = os.path.join(VCS_DIR, head)
        if os.path.exists(refpath):
            val = open(refpath, "r").read().strip()
            return val if val else None
        else:
            return None
    else:
        return head


def update_ref(ref: str, commit_id: str):
    """ref: 'refs/heads/<name>' or commit id directly to HEAD"""
    if ref.startswith("refs/"):
        p = os.path.join(VCS_DIR, ref)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(commit_id)
    else:
        write_HEAD(commit_id)


# ---------- Commits ----------
def write_commit(commit_obj: dict) -> str:
    serialized = json.dumps(commit_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf8")
    cid = sha1_bytes(serialized)[:12]
    path = os.path.join(COMMITS, cid + ".json")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf8") as f:
            json.dump(commit_obj, f, indent=2, ensure_ascii=False)
    return cid


def read_commit(commit_id: str) -> dict:
    path = os.path.join(COMMITS, commit_id + ".json")
    if not os.path.exists(path):
        raise FileNotFoundError(f"commit {commit_id} not found")
    return read_json(path)


# ---------- High-level operations ----------
def cmd_init(args):
    if os.path.isdir(VCS_DIR):
        print("Repository already initialized.")
        return
    os.makedirs(OBJECTS)
    os.makedirs(COMMITS)
    os.makedirs(REFS_HEADS)
    # empty index
    save_index({})
    init_head()
    # optional config
    cfg = {"author_name": "", "author_email": ""}
    write_json(CONFIG_FILE, cfg)
    print("Initialized empty myvcs repository in .myvcs/")


def cmd_add(args):
    ensure_repo_exists()
    if len(args) < 1:
        die("Usage: add <path> [<path> ...]")
    index = load_index()
    for p in args:
        if not os.path.exists(p):
            print(f"Warning: {p} does not exist; skipping.")
            continue
        if os.path.isdir(p):
            # add files recursively
            for dirpath, dirnames, filenames in os.walk(p):
                for fn in filenames:
                    full = os.path.join(dirpath, fn)
                    rel = relativize(full)
                    h = store_blob(full)
                    index[rel] = h
                    print(f"added {rel}")
        else:
            rel = relativize(p)
            h = store_blob(p)
            index[rel] = h
            print(f"added {rel}")
    save_index(index)


def cmd_status(args):
    ensure_repo_exists()
    index = load_index()
    head_commit = resolve_HEAD_commit()
    head_tree = {}
    if head_commit:
        try:
            cobj = read_commit(head_commit)
            head_tree = cobj.get("tree", {})
        except FileNotFoundError:
            head_tree = {}
    working_files = list_working_files()

    staged = []
    modified = []
    untracked = []

    # Compute current hashes for tracked files
    for wf in working_files:
        # skip files inside .myvcs
        if wf.startswith(".myvcs"):
            continue
        full = os.path.join(ROOT, wf)
        try:
            h = sha1_file(full)
        except Exception:
            continue
        if wf in index:
            if index[wf] != h:
                staged.append(wf)  # staged but content changed since staging
        elif wf in head_tree:
            if head_tree[wf] != h:
                modified.append(wf)
        else:
            untracked.append(wf)

    print("=== Status ===")
    if staged:
        print("Staged (changed since staging):")
        for s in staged:
            print("  ", s)
    else:
        print("No changed files staged.")

    if modified:
        print("Modified (not staged):")
        for m in modified:
            print("  ", m)
    else:
        print("No modified files (w.r.t HEAD).")

    if untracked:
        print("Untracked files:")
        for u in untracked:
            print("  ", u)
    else:
        print("No untracked files.")


def cmd_commit(args):
    ensure_repo_exists()
    # usage: commit -m "message"
    if "-m" not in args:
        die('Usage: commit -m "message"')
    mindex = args.index("-m")
    if mindex + 1 >= len(args):
        die('Commit message missing: commit -m "message"')
    message = " ".join(args[mindex + 1:]).strip()
    if not message:
        die("Commit message empty.")

    index = load_index()
    if not index:
        print("Nothing to commit (index empty).")
        return

    parent = resolve_HEAD_commit()
    commit_obj = {
        "message": message,
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "parent": parent,
        "tree": index.copy()
    }
    cid = write_commit(commit_obj)

    # update current branch ref
    head = read_HEAD()
    if head and head.startswith("refs/"):
        refpath = os.path.join(VCS_DIR, head)
        os.makedirs(os.path.dirname(refpath), exist_ok=True)
        with open(refpath, "w") as f:
            f.write(cid)
    else:
        # detached HEAD -> write commit id directly
        write_HEAD(cid)

    # clear index (simulate staged -> committed)
    save_index({})
    print(f"Committed {cid} - {message}")


def cmd_log(args):
    ensure_repo_exists()
    cur = resolve_HEAD_commit()
    if not cur:
        print("No commits yet.")
        return
    while cur:
        try:
            c = read_commit(cur)
        except FileNotFoundError:
            break
        print("commit", cur)
        print("Date:", c.get("timestamp"))
        print()
        print("   ", c.get("message"))
        print()
        cur = c.get("parent")


def working_tree_dirty() -> bool:
    """Return True if there are unstaged changes or untracked files that might be overwritten."""
    index = load_index()
    head_commit = resolve_HEAD_commit()
    head_tree = {}
    if head_commit:
        try:
            head_tree = read_commit(head_commit).get("tree", {})
        except FileNotFoundError:
            head_tree = {}

    working_files = list_working_files()
    # check differences between work and index/head
    # 1) any tracked file in index changed since staging?
    for path, idx_hash in index.items():
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            # deletion is a change
            return True
        if sha1_file(full) != idx_hash:
            return True
    # 2) any files in HEAD changed but not staged?
    for path, head_hash in head_tree.items():
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            return True
        if sha1_file(full) != head_hash and path not in index:
            # modified in working copy and not staged
            return True
    # 3) untracked files that would be overwritten by checkout/merge: conservatively, if file exists that is not in head/index and target commit would restore it, safer to flag; simpler: consider any untracked file as dirty
    # For safety, treat presence of any untracked files as dirty only if they exist (this is conservative).
    for wf in working_files:
        if wf not in index and (not head_tree or wf not in head_tree):
            # skip vcs script itself
            if wf == os.path.basename(__file__):
                continue
            # untracked file exists
            return True
    return False


def cmd_checkout(args):
    ensure_repo_exists()
    if len(args) < 1:
        die("Usage: checkout <commit-id|branch>")
    target = args[0]

    if working_tree_dirty():
        die("Working tree has unstaged/uncommitted changes. Commit or stash before checkout.")

    # if branch name provided
    branch_ref = os.path.join("refs", "heads", target)
    branch_path = os.path.join(VCS_DIR, branch_ref)
    commit_id = None
    if os.path.exists(branch_path):
        commit_id = open(branch_path).read().strip() or None
        # update HEAD to point to branch
        write_HEAD(f"refs/heads/{target}")
    else:
        # treat as commit id (allow prefix match)
        commit_id = find_commit_by_prefix(target)
        if not commit_id:
            die("Target commit/branch not found.")
        # set detached HEAD to commit id
        write_HEAD(commit_id)

    # if commit_id is None -> branch exists but empty -> clear working tree
    if commit_id is None:
        # remove tracked files
        # safe: only remove files recorded in HEAD? already detached; just remove nothing
        print(f"Switched to branch {target} (no commits yet).")
        return

    # restore files from commit tree
    try:
        commit_obj = read_commit(commit_id)
    except FileNotFoundError:
        die("Commit object missing.")
    tree = commit_obj.get("tree", {})

    # remove files present in working tree that are tracked in current HEAD but not in new tree
    cur_head = resolve_HEAD_commit()  # after we wrote HEAD above, but read current commit before update? acceptable
    # For safety, don't remove files; instead overwrite files present in tree and leave others intact.

    for relpath, blob_hash in tree.items():
        obj_bytes = read_blob(blob_hash)
        target_path = os.path.join(ROOT, relpath)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "wb") as f:
            f.write(obj_bytes)
        print("Restored", relpath)
    print(f"Checked out {commit_id}.")


def find_commit_by_prefix(prefix: str):
    """Allow short prefix lookup. Return commit id (12 chars) or None."""
    if not prefix:
        return None
    # search exact first
    candidate = os.path.join(COMMITS, prefix + ".json")
    if os.path.exists(candidate):
        return prefix
    # prefix search
    for fname in os.listdir(COMMITS):
        if fname.endswith(".json") and fname.startswith(prefix):
            return fname[:-5]
    return None


def cmd_diff(args):
    ensure_repo_exists()
    if len(args) < 1:
        die("Usage: diff <path>")
    path = relativize(args[0])
    index = load_index()
    head_commit = resolve_HEAD_commit()
    head_tree = {}
    if head_commit:
        try:
            head_tree = read_commit(head_commit).get("tree", {})
        except:
            head_tree = {}

    work_path = os.path.join(ROOT, path)
    work_exists = os.path.exists(work_path)
    work_contents = open(work_path, "r", encoding="utf8").read().splitlines() if work_exists else []

    idx_hash = index.get(path)
    idx_contents = read_blob(idx_hash).decode("utf8").splitlines() if idx_hash else []

    head_hash = head_tree.get(path)
    head_contents = read_blob(head_hash).decode("utf8").splitlines() if head_hash else []

    # simple diffs: show differences between HEAD and work, or index and work
    print(f"--- diff for {path}")
    base = head_contents if head_contents else []
    other = work_contents
    # naive line-by-line diff
    maxl = max(len(base), len(other))
    for i in range(maxl):
        a = base[i] if i < len(base) else ""
        b = other[i] if i < len(other) else ""
        if a != b:
            print(f"{i+1}: -{a}")
            print(f"{i+1}: +{b}")


def cmd_branch(args):
    ensure_repo_exists()
    if not args:
        # list branches
        heads = os.listdir(REFS_HEADS)
        head = read_HEAD()
        cur = None
        if head and head.startswith("refs/heads/"):
            cur = head[len("refs/heads/"):]
        for h in heads:
            mark = "*" if h == cur else " "
            print(f"{mark} {h}")
        return
    sub = args[0]
    if sub in ("create", "add"):
        if len(args) < 2:
            die("Usage: branch create <name>")
        name = args[1]
        refpath = os.path.join(REFS_HEADS, name)
        if os.path.exists(refpath):
            die("Branch already exists.")
        cur_commit = resolve_HEAD_commit() or ""
        with open(refpath, "w") as f:
            f.write(cur_commit)
        print(f"Branch {name} created at {cur_commit or 'EMPTY'}.")
        return
    if sub in ("switch", "checkout"):
        if len(args) < 2:
            die("Usage: branch switch <name>")
        name = args[1]
        ref = os.path.join("refs", "heads", name)
        refpath = os.path.join(VCS_DIR, ref)
        if not os.path.exists(refpath):
            die("Branch does not exist.")
        write_HEAD(ref)
        print(f"Switched to branch {name}.")
        return
    die("Unknown branch subcommand. Use: branch [list] | create <name> | switch <name>")


def build_commit_ancestors(commit_id: str):
    """Return set of all ancestor commit ids for commit_id (inclusive)."""
    out = set()
    cur = commit_id
    while cur:
        if cur in out:
            break
        out.add(cur)
        try:
            cobj = read_commit(cur)
        except FileNotFoundError:
            break
        cur = cobj.get("parent")
    return out


def find_common_ancestor(a: str, b: str):
    if not a or not b:
        return None
    a_anc = build_commit_ancestors(a)
    cur = b
    while cur:
        if cur in a_anc:
            return cur
        try:
            cobj = read_commit(cur)
        except FileNotFoundError:
            break
        cur = cobj.get("parent")
    return None


from typing import Optional

def three_way_merge_text(base_bytes: Optional[bytes], ours_bytes: Optional[bytes], theirs_bytes: Optional[bytes]):
    """Return (merged_bytes, conflict_flag). For simplicity do line-based merge with conflict markers."""
    base = base_bytes.decode("utf8").splitlines() if base_bytes is not None else []
    ours = ours_bytes.decode("utf8").splitlines() if ours_bytes is not None else []
    theirs = theirs_bytes.decode("utf8").splitlines() if theirs_bytes is not None else []

    # naive algorithm: if ours == base -> take theirs; if theirs == base -> take ours;
    # if ours == theirs -> take ours; else conflict -> create conflict markers.
    merged_lines = []
    maxl = max(len(base), len(ours), len(theirs))
    conflict = False
    for i in range(maxl):
        b = base[i] if i < len(base) else ""
        o = ours[i] if i < len(ours) else ""
        t = theirs[i] if i < len(theirs) else ""
        if o == t:
            merged_lines.append(o)
        elif o == b and t != b:
            merged_lines.append(t)
        elif t == b and o != b:
            merged_lines.append(o)
        else:
            # conflict
            conflict = True
            merged_lines.append("<<<<<<< OURS")
            merged_lines.append(o)
            merged_lines.append("=======")
            merged_lines.append(t)
            merged_lines.append(">>>>>>> THEIRS")
    return ("\n".join(merged_lines) + ("\n" if merged_lines else "")).encode("utf8"), conflict


def cmd_merge(args):
    ensure_repo_exists()
    if len(args) < 1:
        die("Usage: merge <branch>")
    branch = args[0]
    if working_tree_dirty():
        die("Working tree has unstaged/uncommitted changes. Commit or stash before merging.")

    branch_ref = os.path.join(REFS_HEADS, branch)
    if not os.path.exists(branch_ref):
        die("Branch not found.")
    theirs_commit = open(branch_ref).read().strip() or None
    ours_commit = resolve_HEAD_commit()
    if theirs_commit is None:
        die("Branch has no commits to merge.")

    if ours_commit is None:
        # fast-forward: check out theirs
        print("Fast-forward (no commits on current branch). Checking out target commit.")
        # set current branch ref to theirs
        head = read_HEAD()
        if not head.startswith("refs/"):
            die("Current HEAD is detached; cannot fast-forward.")
        update_ref(head, theirs_commit)
        # restore files
        cmd_checkout([theirs_commit])
        return

    base = find_common_ancestor(ours_commit, theirs_commit)
    print(f"Common ancestor: {base or 'None'}")
    # collect union of files across base/ours/theirs
    base_tree = read_commit(base).get("tree", {}) if base else {}
    ours_tree = read_commit(ours_commit).get("tree", {})
    theirs_tree = read_commit(theirs_commit).get("tree", {})

    all_files = set(base_tree.keys()) | set(ours_tree.keys()) | set(theirs_tree.keys())
    conflict_files = []
    for f in sorted(all_files):
        base_h = base_tree.get(f)
        ours_h = ours_tree.get(f)
        theirs_h = theirs_tree.get(f)
        base_b = read_blob(base_h) if base_h else None
        ours_b = read_blob(ours_h) if ours_h else None
        theirs_b = read_blob(theirs_h) if theirs_h else None

        merged_bytes, conflicted = three_way_merge_text(base_b, ours_b, theirs_b)
        target_path = os.path.join(ROOT, f)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "wb") as wf:
            wf.write(merged_bytes)
        if conflicted:
            conflict_files.append(f)
            print("Conflict in", f)
        else:
            # store merged as staged blob (we'll auto-add merged result to index)
            h = sha1_bytes(merged_bytes)
            # write object if missing
            obj_p = os.path.join(OBJECTS, h)
            if not os.path.exists(obj_p):
                with open(obj_p, "wb") as of:
                    of.write(merged_bytes)
            # stage the merged file
            idx = load_index()
            idx[f] = h
            save_index(idx)

    if conflict_files:
        print("Merge completed with conflicts. Resolve them, then 'vcs.py commit -m \"merge\"'.")
    else:
        print("Merge completed with no conflicts; please run 'vcs.py commit -m \"Merge <branch> into <current>\"' to finalize.")


# ---------- CLI dispatcher ----------
def usage():
    print("vcs.py - mini VCS")
    print("Commands:")
    print("  init")
    print("  add <path> [<path> ...]")
    print('  commit -m "message"')
    print("  status")
    print("  log")
    print("  checkout <commit-id|branch>")
    print("  diff <path>")
    print("  branch [list] | create <name> | switch <name>")
    print("  merge <branch>")
    print()
    print("Examples:")
    print("  python vcs.py init")
    print("  python vcs.py add README.md")
    print('  python vcs.py commit -m "Initial commit"')
    print('python3 vcs.py log')
    print("  python3 vcs.py status")
    print("  python3 vcs.py checkout <commit_id>")

def main(argv):
    if len(argv) < 2:
        usage()
        return
    cmd = argv[1]
    args = argv[2:]
    if cmd == "init":
        cmd_init(args)
    elif cmd == "add":
        cmd_add(args)
    elif cmd == "status":
        cmd_status(args)
    elif cmd == "commit":
        cmd_commit(args)
    elif cmd == "log":
        cmd_log(args)
    elif cmd == "checkout":
        cmd_checkout(args)
    elif cmd == "diff":
        cmd_diff(args)
    elif cmd == "branch":
        cmd_branch(args)
    elif cmd == "merge":
        cmd_merge(args)
    else:
        die("Unknown command: " + cmd)


if __name__ == "__main__":
    main(sys.argv)

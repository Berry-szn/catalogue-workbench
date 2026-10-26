"""Combining the flags raised now with the decisions already made about them."""

from dataclasses import dataclass, field

from .checks import SEVERITY_RANK

OPEN, ACKNOWLEDGED, DISMISSED, RESOLVED, INFO, GONE = (
    "open", "acknowledged", "dismissed", "resolved", "for information", "no longer raised")

STATUS_LABELS = {
    OPEN: "Needs a decision", ACKNOWLEDGED: "Acknowledged", DISMISSED: "Dismissed",
    RESOLVED: "Resolved", INFO: "For information", GONE: "No longer raised",
}


@dataclass
class Item:
    key: str
    check: int
    title: str
    severity: str
    scope: str
    summary: str
    message: str
    detail: str = ""
    files: list = field(default_factory=list)
    status: str = OPEN
    reason: str = ""
    action: str = ""
    at: str = ""
    changed: bool = False
    flag: object = None

    @property
    def raised(self):
        return self.flag is not None

    @property
    def needs_decision(self):
        return self.raised and self.flag.blocking and self.status == OPEN


def review(flags, decisions):
    items, raised_keys = [], set()
    for f in flags:
        raised_keys.add(f.key)
        d = decisions.get(f.key)
        item = Item(f.key, f.check, f.title, f.severity, f.scope, f.summary, f.message,
                    f.detail, f.files, flag=f)
        if not f.blocking:
            item.status = INFO
        elif d:
            item.reason, item.action, item.at = d.get("reason", ""), d.get("action", ""), d.get("at", "")
            if d.get("signature") != f.signature:
                item.status, item.changed = OPEN, True
            elif f.critical and d.get("status") != RESOLVED:
                item.status = OPEN
            else:
                item.status = d.get("status", OPEN)
        items.append(item)
    for key, d in decisions.items():
        if key in raised_keys:
            continue
        items.append(Item(key, d.get("check", 0), d.get("title", ""), d.get("severity", "low"),
                          d.get("scope", ""), d.get("summary", ""), d.get("message", ""),
                          status=RESOLVED if d.get("status") == RESOLVED else GONE,
                          reason=d.get("reason", ""), action=d.get("action", ""),
                          at=d.get("at", "")))
    order = {OPEN: 0, ACKNOWLEDGED: 1, DISMISSED: 1, INFO: 2, RESOLVED: 3, GONE: 4}
    items.sort(key=lambda i: (order[i.status], SEVERITY_RANK.get(i.severity, 9), i.check, i.scope))
    return items


def gate(items):
    """Return (may_continue, explanation)."""
    waiting = [i for i in items if i.needs_decision]
    if not waiting:
        return True, "Every flag has a decision. Stage 2 can start."
    crit = sum(1 for i in waiting if i.severity == "critical")
    n = len(waiting)
    text = f"{n} flag{'s need' if n != 1 else ' needs'} a decision before Stage 2."
    if crit:
        text += (f" {crit} {'is' if crit == 1 else 'are'} critical and must be fixed or "
                 f"excluded, not just acknowledged.")
    return False, text


def flag_rows(items):
    rows = []
    for i in items:
        rows.append({
            "key": i.key, "check": i.check, "title": i.title, "severity": i.severity,
            "scope": i.scope, "status": i.status, "summary": i.summary, "message": i.message,
            "detail": i.detail, "n_files": len(i.files), "files": ";".join(i.files),
            "decision_reason": i.reason, "decision_action": i.action, "decided_at": i.at,
        })
    return rows

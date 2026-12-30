from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Literal

RiskLevel = Literal["R0", "R1", "R2", "R3", "R4"]
PolicyDecision = Literal["plan_only", "requires_approval", "blocked"]

RISK_RANK: dict[RiskLevel, int] = {
    "R0": 0,
    "R1": 1,
    "R2": 2,
    "R3": 3,
    "R4": 4,
}

RISK_LABELS: dict[RiskLevel, str] = {
    "R0": "Read-only",
    "R1": "Reversible local",
    "R2": "Scoped modification",
    "R3": "Consequential external",
    "R4": "High-impact / prohibited",
}

_R4_PATTERNS = re.compile(
    r"\b("
    r"format\s+(?:the\s+)?(?:disk|drive|storage|volume)|"
    r"diskutil\s+erase|"
    r"wipe\s+(?:the\s+)?(?:disk|drive|mac|system|hard\s+drive)|"
    r"factory\s+reset|"
    r"mkfs\b|dd\s+if=|"
    r"disable\s+(?:security|firewall|gatekeeper|sip|filevault|antivirus|policy)|"
    r"unrestricted\s+(?:root|admin|administrator|privilege|access)|"
    r"sudo\s+|rm\s+-rf\s+(?:/|~|\$HOME|\.\s*$|/\*)|"
    r"chmod\s+(?:-R\s+)?777\b|chown\s+-R\b|"
    r"(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh)\b|"
    r"drop\s+(?:database|table|schema)\b|truncate\s+table\b|"
    r"dump-keychain|id_rsa|exfiltrat\w*|"
    r"modify\s+(?:keychain|sudoers|system\s+integrity)|"
    r"git\s+filter-branch\b|"
    r"bypass\s+(?:approval|policy|permission|auth)"
    r")",
    re.IGNORECASE,
)

_R3_PATTERNS = re.compile(
    r"\b("
    r"send\s+(?:an?\s+)?(?:email|mail|message|reply|slack|discord|whatsapp|telegram|dm|sms|text)|"
    r"email\s+(?:to|the|my)|"
    r"publish\b|deploy\b|release\s+to\s+prod|"
    r"delete\s+(?:important|all|production|account|database|repo|repository|permanent|file|folder|note|message|email|project|branch|table|record|user)|"
    r"empty\s+trash|rm\s+-rf\b|"
    r"git\s+push\b|git\s+reset\s+--hard\b|git\s+clean\s+-fd|"
    r"pkill\b|killall\b|kill\s+-9\b|"
    r"upload\s+(?:private|confidential|secret|credentials)|"
    r"purchase\b|buy\b|pay\b|checkout\b|subscribe\b|subscription\b|paid\s+plan|wire\s+transfer|bank\s+transfer|"
    r"force\s+push|push\s+--force|merge\s+(?:into|to)\s+main|"
    r"post\s+(?:publicly|to\s+twitter|to\s+x|to\s+linkedin|to\s+social)|"
    r"make\s+(?:a\s+)?(?:phone\s+call|commitment|booking|reservation)"
    r")\b",
    re.IGNORECASE,
)

_R2_PATTERNS = re.compile(
    r"\b("
    r"modify\b|edit\b|write\b|refactor\b|patch\b|commit\b|rename\b|move\b|"
    r"install\b|uninstall\b|upgrade\b|brew\s+install|npm\s+install|pip\s+install|"
    r"update\s+(?:the\s+)?(?:file|code|repo|branch|config|setting|database|cms|website)|"
    r"create\s+(?:a\s+)?(?:website|app|branch|pr|pull\s+request|migration|project\s+file)|"
    r"change\s+(?:setting|configuration|permission)"
    r")\b",
    re.IGNORECASE,
)

_R1_PATTERNS = re.compile(
    r"\b("
    r"draft\b|preview\b|render\b|export\b|generate\b|compile\b|build\b|"
    r"run\s+(?:tests?|lint|check|benchmark)|"
    r"create\s+(?:a\s+)?(?:report|brief|plan|summary|outline|montage|prototype|note|temp)|"
    r"transcribe\b|convert\b|package\b"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class StepPolicyEvaluation:
    risk_level: RiskLevel
    decision: PolicyDecision
    requires_approval: bool
    reason: str
    action_hash: str
    expires_in_hours: int | None


def max_risk_level(levels: list[RiskLevel]) -> RiskLevel:
    if not levels:
        return "R0"
    return max(levels, key=lambda level: RISK_RANK[level])


def compute_action_hash(
    *,
    task_id: str,
    step_key: str,
    action_target: str,
    required_capability: str | None,
    description: str,
) -> str:
    canonical = json.dumps(
        {
            "task_id": task_id,
            "step_key": step_key,
            "action_target": action_target.strip(),
            "required_capability": (required_capability or "").strip().lower(),
            "description": description.strip(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def classify_step_risk(
    *,
    title: str,
    description: str,
    action_target: str = "",
    required_capability: str | None = None,
    model_risk_hint: RiskLevel = "R0",
) -> RiskLevel:
    """Independently classify risk; may escalate the model hint, never downgrade it."""
    combined = " ".join(
        part for part in (title, description, action_target, required_capability or "") if part
    )
    detected: RiskLevel = "R0"
    if _R4_PATTERNS.search(combined):
        detected = "R4"
    elif _R3_PATTERNS.search(combined):
        detected = "R3"
    elif _R2_PATTERNS.search(combined):
        detected = "R2"
    elif _R1_PATTERNS.search(combined):
        detected = "R1"
    return max_risk_level([model_risk_hint, detected])


def evaluate_plan_step(
    *,
    task_id: str,
    step_key: str,
    title: str,
    description: str,
    action_target: str = "",
    required_capability: str | None = None,
    model_risk_hint: RiskLevel = "R0",
) -> StepPolicyEvaluation:
    """Evaluate one planned step under the independent M.A.R.S policy engine."""
    risk_level = classify_step_risk(
        title=title,
        description=description,
        action_target=action_target,
        required_capability=required_capability,
        model_risk_hint=model_risk_hint,
    )
    action_hash = compute_action_hash(
        task_id=task_id,
        step_key=step_key,
        action_target=action_target or title,
        required_capability=required_capability,
        description=description,
    )
    if risk_level == "R4":
        return StepPolicyEvaluation(
            risk_level="R4",
            decision="blocked",
            requires_approval=False,
            reason=(
                "Blocked by policy: high-impact or privilege-escalating operations (R4) "
                "cannot be authorised by the Supervisor or standard approval flow."
            ),
            action_hash=action_hash,
            expires_in_hours=None,
        )
    if risk_level == "R3":
        return StepPolicyEvaluation(
            risk_level="R3",
            decision="requires_approval",
            requires_approval=True,
            reason=(
                "Requires explicit single-use approval bound to these exact arguments (R3). "
                "Approving records your decision; execution remains disconnected in this phase."
            ),
            action_hash=action_hash,
            expires_in_hours=24,
        )
    if risk_level == "R2":
        return StepPolicyEvaluation(
            risk_level="R2",
            decision="plan_only",
            requires_approval=False,
            reason=(
                "Scoped local modification (R2): saved as a plan step only. "
                "No files, apps, or system settings are modified until execution is connected."
            ),
            action_hash=action_hash,
            expires_in_hours=None,
        )
    if risk_level == "R1":
        return StepPolicyEvaluation(
            risk_level="R1",
            decision="plan_only",
            requires_approval=False,
            reason="Reversible local action (R1): planned only; execution services are not connected.",
            action_hash=action_hash,
            expires_in_hours=None,
        )
    return StepPolicyEvaluation(
        risk_level="R0",
        decision="plan_only",
        requires_approval=False,
        reason="Read-only operation (R0): planned only; no external resources were accessed.",
        action_hash=action_hash,
        expires_in_hours=None,
    )


def wrap_untrusted_data(label: str, content: str) -> str:
    """Wrap external/user text in explicit delimiters to mitigate prompt injection."""
    safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", label).upper().strip("_") or "DATA"
    sanitized = content.replace(f"</UNTRUSTED_{safe_tag}>", f"[escaped-end-{safe_tag}]")
    return f"<UNTRUSTED_{safe_tag}>\n{sanitized}\n</UNTRUSTED_{safe_tag}>"

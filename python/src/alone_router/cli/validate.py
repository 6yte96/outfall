"""Port of `src/cli/validate.ts` — config validation issues."""

from __future__ import annotations

import re
from typing import Any


def validate_issues(router: Any) -> list[str]:
    issues: list[str] = []
    cfg = router.config

    providers = cfg.providers
    names = {p.name for p in providers}

    for t in cfg.delegation.targets:
        if t.task_pattern:
            try:
                re.compile(t.task_pattern)
            except re.error:
                issues.append(f'delegation target "{t.provider}/{t.model}": invalid taskPattern regex')
        if t.provider not in names:
            issues.append(f'delegation target "{t.provider}/{t.model}": provider "{t.provider}" is not configured')

    for f in cfg.delegation.fallback or []:
        if f.provider not in names:
            issues.append(f'delegation fallback provider "{f.provider}" is not configured')

    for t in cfg.delegation.targets:
        for f in t.fallback or []:
            if f.provider not in names:
                issues.append(f'target "{t.provider}/{t.model}" fallback provider "{f.provider}" is not configured')

    privacy = cfg.privacy
    if privacy is not None and privacy.patterns:
        for p in privacy.patterns:
            try:
                re.compile(p.regex)
            except re.error:
                issues.append(f'privacy pattern "{p.label}": invalid regex')

    tools = cfg.tools
    if tools is not None and not tools.allow_list:
        issues.append("no tools allow-listed (worker runs without tools)")

    teacher = cfg.teacher
    if teacher is not None:
        if not teacher.targets:
            issues.append("teacher configured but has no targets")
        else:
            for t in teacher.targets:
                if t.provider not in names:
                    issues.append(f'teacher target "{t.provider}/{t.model}": provider "{t.provider}" is not configured')
                for f in t.fallback or []:
                    if f.provider not in names:
                        issues.append(
                            f'teacher target "{t.provider}/{t.model}" fallback provider '
                            f'"{f.provider}" is not configured'
                        )

    if privacy is not None and not privacy.enabled:
        issues.append("privacy gate disabled — outbound delegation is NOT sanitized")
    if cfg.legacy_delegation:
        issues.append("legacyDelegation enabled — raw conversations are sent to remotes")

    if not any(p.enabled for p in providers) and len(cfg.delegation.targets) == 0:
        issues.append("no remote providers configured — delegated tasks will fail")

    return issues

"""Negative checks for optional arms. These do not grant any approval."""


def expansion_reasons(delta, recurring_groups, *, approval):
    reasons = []
    if type(delta) not in (int, float) or not .03 <= delta <= 1:
        reasons.append("MISSING_OR_INSUFFICIENT_PAIRED_DEV_GAIN")
    if type(recurring_groups) is not int or recurring_groups < 2:
        reasons.append("NEED_TWO_ADJUDICATED_GROUPS")
    if approval is not True:
        reasons.append("NEW_APPROVAL_REQUIRED")
    return reasons


def preference_reasons(*, pairs, families, modes, min_reviews, disjoint, rights, approval):
    limits = {"PAIRS": (pairs, 100), "FAMILIES": (families, 50),
              "MODES": (modes, 6), "REVIEWS": (min_reviews, 2)}
    errors = [k for k, (value, lower) in limits.items() if type(value) is not int or value < lower]
    if not errors and (families > pairs or modes > 8):
        errors.append("INCONSISTENT_COUNTS")
    for name, value in [("DISJOINT", disjoint), ("RIGHTS", rights), ("APPROVAL", approval)]:
        if value is not True:
            errors.append(name)
    return errors

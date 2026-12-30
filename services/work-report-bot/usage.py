"""Read the installed daily_used_report skill without storing account responses."""
from pathlib import Path
import sys
from compose import TZ, dt, json, subprocess

SCRIPT = Path.home() / ".codex/skills/daily_used_report/scripts/read_usage.py"


def query():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, timeout=60, check=True
    )
    return json.loads(result.stdout)


def bucket_day(label):
    if len(label) == 10:
        return dt.date.fromisoformat(label)
    stamp = dt.datetime.fromisoformat(label.replace("Z", "+00:00"))
    return (stamp.astimezone(TZ) if stamp.tzinfo else stamp).date()


def amount(value):
    if type(value) is not int or value < 0:
        return "接口未提供 | —"
    whole, part = divmod(value, 10000)
    wan = f"{whole}.{part:04d}".rstrip("0").rstrip(".")
    return f"{value:,} | {wan}"


def token_rows(usage, target, today):
    buckets = usage.get("dailyUsageBuckets")
    if not isinstance(buckets, list):
        return ["用量查询失败，暂无可用账单。"]
    values = {}
    duplicate = set()
    for row in buckets:
        day = bucket_day(row["startDate"])
        if day in values:
            duplicate.add(day)
        values[day] = row.get("tokens")
    valid = {d: v for d, v in values.items()
             if d not in duplicate and type(v) is int and v >= 0 and d <= today}
    previous = target - dt.timedelta(days=1)
    lines = ["| Token 用量 | 接口统计值 | 万 token |", "|---|---:|---:|"]
    for d, label in [(target, "当日"), (previous, "前一日")]:
        if d in duplicate:
            value = "重复账单，未计入 | —"
        elif d not in values:
            value = "尚未入账 | —"
        else:
            value = amount(values[d])
        lines.append(f"| {label}（{d}） | {value} |")
    month = [d for d in valid if target.replace(day=1) <= d <= target]
    if month:
        total = amount(sum(valid[d] for d in month))
        lines.append(f"| 当月已入账（截至 {max(month)}，{len(month)}/{target.day} 天） | {total} |")
    else:
        lines.append("| 当月累计 | 暂无可用账单 | — |")
    lifetime = (usage.get("summary") or {}).get("lifetimeTokens")
    lines.append(f"| 历史累计（查询时） | {amount(lifetime)} |")
    lines.append(f"\n最新可用统计日期为 {max(valid) if valid else '未知'}。")
    if len(month) < target.day and month:
        missing = "、".join(str(i) for i in range(1, target.day + 1)
                           if target.replace(day=i) not in valid)
        lines.append(f"当月截至 {target} 未计入 {missing} 日。")
    if any(len(row["startDate"]) == 10 for row in buckets):
        lines.append("日用量按接口日期桶展示，接口未注明分桶时区，无法精确重分桶为上海自然日。")
    return lines


def quota_rows(rates):
    groups = rates.get("rateLimitsByLimitId")
    if not groups and rates.get("rateLimits"):
        group = rates["rateLimits"]
        groups = {group.get("limitId") or "codex": group}
    if not groups:
        return ["额度查询失败，暂无额度信息。"]
    lines = ["| 额度 | 已用 | 窗口长度 | 重置时间（北京时间） |", "|---|---|---|---|"]
    names = {"codex": "Codex", "codex_bengalfox": "Spark"}
    unknown = "接口未提供"
    plans = []
    for key in sorted(groups, key=lambda k: (k != "codex", k != "codex_bengalfox", k)):
        group = groups[key] or {}
        name = names.get(key, key)
        plans.append((name, group.get("planType") or unknown))
        for slot, label in [("primary", "短期"), ("secondary", "每周")]:
            window = group.get(slot)
            if not window:
                continue
            title = name
            if key == "codex_bengalfox" or group.get("secondary"):
                title += " " + (label if key == "codex_bengalfox" else ("窗口一" if slot == "primary" else "窗口二"))
            mins = window.get("windowDurationMins")
            length = unknown
            if mins is not None:
                length = f"{mins:,} 分钟"
                if mins and mins % 1440 == 0:
                    length += f"（{mins // 1440} 天）"
                elif mins and mins % 60 == 0:
                    length += f"（{mins // 60} 小时）"
            stamp = window.get("resetsAt")
            reset = dt.datetime.fromtimestamp(stamp, TZ).strftime("%F %T") if stamp is not None else unknown
            pct = window.get("usedPercent")
            used = f"{pct}%" if pct is not None else unknown
            lines.append(f"| {title} | {used} | {length} | {reset} |")
    plan = plans[0][1] if len(set(p for _, p in plans)) == 1 else "、".join(f"{n} {p}" for n, p in plans)
    return lines + [f"\nplanType 为 {plan}。"]


def reports(day):
    result = query()
    now = dt.datetime.fromisoformat(result["queriedAt"].replace("Z", "+00:00")).astimezone(TZ)
    if now.date() != day:
        raise ValueError("usage date changed")
    quota = quota_rows(result.get("rateLimits") or {})
    for offset in range(5, 0, -1):
        target = day - dt.timedelta(days=offset)
        title = f"{target} Codex 用量日报"
        lines = [f"### {title}", f"\n查询时间 {now:%F %T}（北京时间）\n"]
        lines.extend(token_rows(result.get("usage") or {}, target, day))
        lines.append("\n#### 查询时的实时额度\n")
        lines.extend(quota)
        lines.append("本次未使用历史聊天或本机会话日志，未估算，未重置额度或修改账户状态。")
        yield target, dict(kind="usage", title=title, text="\n".join(lines))

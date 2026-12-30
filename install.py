"""安装 PM、调研助手、数据分析师、Agent 工程师、用户反馈核查员、测试工程师和九项共用技能，保留同名项目技能与已有个人指令。"""

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MIN_PYTHON = (3, 9)
SKILLS = {
    "product-manager": ROOT / "roles/product-manager",
    "product-feature-news": ROOT / "roles/product-feature-news",
    "data-analyst": ROOT / "roles/data-analyst",
    "agent-engineer": ROOT / "roles/agent-engineer",
    "feedbacker": ROOT / "roles/feedbacker",
    "test-engineer": ROOT / "roles/test-engineer",
    "mobile-test-cases": ROOT / "shared/mobile-test-cases",
    "mobile-test-acceptance": ROOT / "shared/mobile-test-acceptance",
    "final-version-comparison": ROOT / "shared/final-version-comparison",
    "latest-version": ROOT / "shared/latest-version",
    "daily-work-report": ROOT / "shared/daily-work-report",
    "stylist-weekly-report": ROOT / "shared/stylist-weekly-report",
    "red-circle-docs": ROOT / "shared/red-circle-docs",
    "oss-upload": ROOT / "shared/oss-upload",
    "report-publish": ROOT / "shared/report-publish",
}
MARKER = "<!-- pm-skill:version-routing -->"
RESEARCH_MARKER = "<!-- pm-skill:feature-news -->"
ANALYST_MARKER = "<!-- mobile-skills:data-analyst -->"
ENGINEER_MARKER = "<!-- mobile-skills:agent-engineer -->"
FEEDBACKER_MARKER = "<!-- mobile-skills:feedbacker -->"
TESTER_MARKER = "<!-- mobile-skills:test-engineer -->"
TESTER_RULE = """直接称呼「测试工程师」或 tester（大小写不限），或要求为移动端版本编写测试用例、验收功能与 UI、复测问题时，使用 `$test-engineer`。只打招呼时简短回应。先核对已登记的项目、市场和版本。优先支持国内，海外必须单独登记，不能混用。用 `$mobile-test-cases` 按 iOS 和 Android 各自的确切提交及正式 PRD 编写用例，用 `$mobile-test-acceptance` 分端验收。界面样式按当前版本 UI 稿，功能与业务规则以已确认的需求文档为准。区分源码检查、模拟和设备实测，不把未测项标为通过。测试用模拟数据，不写业务环境。问题报告经授权后用项目 CI 发布并核实链接，不自动发群或部署应用。"""
FEEDBACKER_RULE = """直接称呼 feedbacker（大小写不限），或按反馈编号、反馈 ID 或账号查询 App 用户反馈、核查个案、按日归档或整理反馈周报时，使用 `$feedbacker`。只打招呼时简短回应，普通提及「反馈」不触发查询。需要核对业务指标、指定账号的 Agent 会话或影响范围时，与 `$data-analyst` 协作。双方先核对项目、市场和环境，只读已授权的同一环境。复杂个案和问题排查默认生成 HTML 核查报告。有发布授权时，经脱敏审核后按原项目 CI 发布，核验线上结果并交付链接。只打招呼、咨询、仅查记录、明确只在本地处理或没有发布授权时均不发布。原始证据留在本机，不代回用户。"""
ENGINEER_RULE = """直接称呼「资深 Agent 工程师」「Agent 工程师」「Agent 开发工程师」，或要求排查、实现、维护国内爱搭衣橱或海外 Stylift 穿搭 Agent 的代码与行为时，使用 `$agent-engineer`。只打招呼就简短回应。使用角色的 `scripts/route.py` 分别核对市场、源码工作树、分支与对应后端。海外共享开发分支与海外正式主线分开。国内与海外正式仓的 main 均经 ACR 自动部署到 Kubernetes，推送前核对上线授权。国内 dev 和 test 同机分配置、分库。产品规划和正式需求交给 PM，单查指标或历史会话交给数据分析师。普通提及 Agent 不触发。遵守当前项目授权、数据隔离和发布要求。"""
ANALYST_RULE = """直接称呼“数据分析师”或小名 data（大小写不限）、说“问 data”“让 data 查”，或明确要求业务统计、漏斗、留存、付费分析或 Agent 历史用户输入查询时，使用 `$data-analyst`。仅打招呼时简短回应，不查询数据。英文句子、变量、代码或字段名中的普通 data 不触发。明确点名 PM 或涉及正式产品决策时，由 `$product-manager` 牵头，数据分析师提供依据。用户明确指定单独使用某项技能时，遵循其指定。分析前通过数据分析师的 `scripts/route.py` 在本机定位已登记的统计工程，核对项目和渠道授权。国内正式（prod）、test、dev 只读指定环境，不跨环境回退。查指定 Agent 会话用 /ops，按时段统计用户输入用统计项目的授权入口。结果脱敏，不触发发布或部署。"""
RESEARCH_RULE = """单独调研、竞品动态和调研记录用 `$product-feature-news`。完成独立调研后保存记录，按已有授权向已绑定的产品钉钉原群交付一次。仅查历史、PM 内部核对、用户要求不发或无授权时不发送。点名 PM 或兼有决策、登记、规划、设计、文档修订时由 `$product-manager` 牵头，调研助手只交回依据。"""
RULE = """指定项目和版本的产品需求与评审，无论来自本地终端、已连接此工作区的 ChatGPT 还是已验权的机器人，先用 `$product-manager` 核对项目与版本。用该技能的 `scripts/route.py` 查本机登记的工程、分支和报告路径。缺失或冲突时只澄清缺项，不猜工作目录。PM 用 `$final-version-comparison` 生成和更新画圈文档，作为正式版本 PRD。标注用 `$red-circle-docs`，对象存储用 `$oss-upload`，报告发布用 `$report-publish`。明确交给 Agent 开发工程师或测试工程师的任务由相应角色负责。沿用各项目的权限、群聊隔离和发布约定。"""
GREETING = """直接称呼 PM（大小写不限）、新产品立项或规划移动版本时使用 `$product-manager`。仅打招呼时简短回应，引用和时间表达不触发。"""


def skill_name(path):
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        head = text.split("---", 2)[1]
        match = re.search(r"(?m)^name:[ \t]*['\"]?([\w-]+)['\"]?[ \t]*$", head)
        if match:
            return match.group(1)
    return path.parent.name


def install(directory, extra=()):
    directory = Path(directory).expanduser().resolve()
    if directory == ROOT or ROOT in directory.parents:
        raise ValueError("请选择仓库以外的技能目录")
    installed = {}
    for location in (directory, *extra):
        for path in sorted(location.glob("*/SKILL.md")):
            if path.is_file():
                installed.setdefault(skill_name(path), path.parent)
    pending = []
    for name, source in SKILLS.items():
        target = directory / name
        if not (source / "SKILL.md").is_file() or skill_name(source / "SKILL.md") != name:
            raise ValueError(f"请核对 {source.relative_to(ROOT)}/SKILL.md")
        if name in installed:
            print(f"跳过已安装的 {name}")
        elif target.exists() or target.is_symlink():
            raise ValueError(f"{name} 路径被占用或链接失效，请先核对。未改动已有文件")
        else:
            pending.append((name, target, source))
    directory.mkdir(parents=True, exist_ok=True)
    for name, target, source in pending:
        target.symlink_to(source, target_is_directory=True)
        print(f"已安装 {name}")
    return [name for name, _, _ in pending]


def read_rules(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("AGENTS.md 不是普通文件，未改写。请核对 PM 入口")
    return path.read_text(encoding="utf-8") if path.exists() else ""


def add_rules(path, previous):
    role_rules = (
        (RESEARCH_MARKER, RESEARCH_RULE),
        (ANALYST_MARKER, ANALYST_RULE),
        (ENGINEER_MARKER, ENGINEER_RULE),
        (FEEDBACKER_MARKER, FEEDBACKER_RULE),
        (TESTER_MARKER, TESTER_RULE),
    )
    missing = [(marker, rule) for marker, rule in role_rules if marker not in previous]
    if MARKER in previous and not missing:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(
        path,
        "a",
        encoding="utf-8",
        opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW, 0o600),
    ) as out:
        if previous:
            out.write("\n" if previous.endswith("\n") else "\n\n")
        if MARKER not in previous:
            out.write(MARKER + "\n")
            if "$product-manager" not in previous:
                out.write("## 移动产品与画圈文档\n\n- " + GREETING + "\n")
            out.write("- " + RULE + "\n")
        out.writelines(f"{marker}\n- {rule}\n" for marker, rule in missing)
    print("已追加移动产品角色入口说明")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_home = Path.home() / ".codex"
    home = Path(os.environ.get("CODEX_HOME") or default_home).expanduser()
    personal = Path.home() / ".agents/skills"
    parser.add_argument("--skills-dir", type=Path, help="仅安装到指定技能目录，不写个人指令")
    parser.add_argument("--without-rules", action="store_true", help="不追加个人指令")
    args = parser.parse_args()
    if sys.version_info[:2] < MIN_PYTHON:
        parser.error("需要 Python 3.9 或更新版本")
    try:
        directory = args.skills_dir or (personal if home == default_home else home / "skills")
        extras = {personal, default_home / "skills", home / "skills"} - {directory}
        rules = home / "AGENTS.md"
        write_rules = not args.skills_dir and not args.without_rules
        previous = read_rules(rules) if write_rules else ""
        added = install(directory, () if args.skills_dir else sorted(extras))
        if write_rules:
            add_rules(rules, previous)
        print(
            f"新增 {len(added)} 个，已安装 {len(SKILLS) - len(added)} 个。请在新的 Codex 会话中核对 /skills。"
        )
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

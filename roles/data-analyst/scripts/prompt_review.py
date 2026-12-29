"""只读复盘材料。只输出计数与受限词表生成的片段，不输出输入、回复或账号。"""

import argparse
import json
import os
import re
import runpy
import sys
from collections import Counter, defaultdict
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Shanghai")
PAGE = 40
# 只把出现的词投影到预设概念，保留先后与否定线索。不分类意图、判错或执行操作。
VOCAB = {
    "否定变更": "不要换 不要更换 不替换 不要动 不想换 不要改 不用换 不要替换",
    "否定穿用": "不要穿 不穿 不用 不要用 不想穿 别穿 别用",
    "否定判断": "不是 不对 不合适 不喜欢",
    "否定存在": "没有 不存在",
    "否定能力": "不能 无法 不可以",
    "否定": "不要 不想 不需要 不行 不要再 否 不",
    "动作": "穿戴 穿着 穿 搭上 用 搭配上",
    "另加": "添加一件 增加 加入 加个 再加",
    "转折": "除了 但 可是 然而 而是",
    "限定变更": "只换 只更换 仅换",
    "疑问": "为什么 怎么 为啥 如何 么 吗 ？ ? 是否",
    "限定": "只要 仅限 只能 只想 仅用 只用",
    "排除": "排除 去掉 移除 避免 禁止",
    "保留": "不变 不换 保留 固定 保持 继续用 不动",
    "另选": "换一套 再来一套 重新搭 换个 换一件 再来 换成 换掉 更换 替换 换下 换一 换套 换",
    "重复": "重复 一样 相同 又是 还是 总是 一直 每次",
    "取消": "取消 停止 撤销 算了",
    "肯定": "好的 可以 确认 确定 同意",
    "条件": "如果 除非 但是 或者 改为",
    "延续": "上次 刚才 刚刚 之前 上一 这一 这套 这件 那件 它们",
    "组合": "搭配 穿搭 怎么穿 穿什么 配一套 配一身 帮我搭 推荐一套",
    "多套": "几套 三套 两套 多套 3套 2套",
    "寻找": "搜索 查找 找到 找出 找一下 推荐 挑选",
    "评价": "评价 怎么样 好看 合适 适合 打分 建议",
    "图片": "图片 照片 图中 看图 效果图",
    "试衣": "试穿 上身效果",
    "生成": "生成 出图 制作",
    "收录": "保存 添加 上传 录入 入柜 收藏",
    "移除": "删除 删掉 清空",
    "个人衣柜": "衣橱 衣柜 自己的衣服 已有单品",
    "购物": "购买 买 商品 链接 电商",
    "气象": "天气 气温 温度 下雨 下雪",
    "城市": "城市 定位 地点",
    "当天": "今天 今日",
    "次日": "明天 明日",
    "未来": "后天 下周 周末",
    "通勤类": "上班 通勤 职场 工作 面试",
    "正式类": "婚礼 正式 商务",
    "日常类": "休闲 逛街 日常 约会",
    "出行类": "旅游 旅行 出游 户外",
    "运动类": "健身 跑步 运动风",
    "保暖类": "暖和 保暖 怕冷 冬天 冬季",
    "清凉类": "凉快 透气 怕热 夏天 夏季",
    "风格类": "风格 简约 韩系 复古 甜美",
    "颜色": "颜色 色系 配色",
    "黑系": "黑色 纯黑",
    "白系": "白色 纯白",
    "红系": "红色",
    "蓝系": "蓝色",
    "灰系": "灰色",
    "深色系": "深色",
    "浅色系": "浅色",
    "短袖类": "短袖",
    "长袖类": "长袖",
    "外层": "外套 夹克 风衣 羽绒服 大衣 西装外套 棉服",
    "内层": "内搭 打底",
    "上装类": "上衣 衬衫 毛衣 卫衣 针织衫 T恤 t恤 背心",
    "裤装类": "裤子 裤 长裤 牛仔裤 短裤",
    "半裙类": "裙子 半身裙 短裙 长裙 裙",
    "连身类": "连衣裙 连体裤",
    "鞋类": "鞋子 鞋 靴子 靴",
    "包类": "包包 手袋 背包 单肩包",
    "饰品类": "配饰 首饰 围巾 帽子 耳环 项链",
    "费用": "积分 扣费 收费 付费 价格 充值 余额 会员",
    "澄清": "请问 告诉我 补充 请选择 你想 想要哪",
    "异常": "失败 出错 重试 稍后 故障 超时 异常 没能 未能",
    "缺少": "不足 不够 没找到 找不到 缺少 暂无 暂时没有 没有找到",
    "稍候": "稍等 等待 正在",
}
LABELS = {term: label for label, words in VOCAB.items() for term in words.split()}
TERMS = re.compile("|".join(map(re.escape, sorted(LABELS, key=len, reverse=True))))
SECTIONS = {
    "实际单品": "实物",
    "文字参考": "参考",
    "找到的单品": "检索",
    "搭配说明": "说明",
    "提醒": "提醒",
    "快捷追问": "追问",
}
FLAGS = {"等待用户确认": "待确认", "等待选择城市": "待选城"}


def concepts(text, limit=14):
    result = []
    for hit in TERMS.finditer(text):
        if len(result) == limit:
            result.append("…")
            break
        result.append(LABELS[hit.group()])
    return "·".join(result) or ("未覆盖" if text.strip() else "空")


def project(result):
    tags = []
    for line in result.splitlines():
        key, sep, val = line.partition("：")
        if line in FLAGS:
            tags.append(FLAGS[line])
        elif sep and key in SECTIONS:
            label = SECTIONS[key]
            if label not in ("说明", "追问"):
                label += "(" + concepts(val, 18) + ")"
            tags.append(label)
        if len(tags) == 16:
            tags.append("…")
            break
    return "/".join(tags) or ("其他结果" if result.strip() else "空")


def window(now, end=None):
    """所有传给本机适配器的时间都是北京时间，精确到分钟。"""
    local = now.astimezone(ZONE).replace(tzinfo=None)
    if end is None:
        stop = local.replace(
            hour=22 if local.hour >= 22 or local.hour < 8 else 8,
            minute=0,
            second=0,
            microsecond=0,
        )
        if stop > local:
            stop -= timedelta(days=1)
    else:
        stop = datetime.strptime(end, "%Y-%m-%dT%H:%M")
        if (
            stop.isoformat(timespec="minutes") != end
            or stop > local
            or stop.hour not in (8, 22)
            or stop.minute
        ):
            raise ValueError
    return stop - timedelta(hours=10 if stop.hour == 8 else 14), stop


def aggregate(rows, start, end, page=1):
    counts, people, sections = Counter(), set(), Counter()
    groups, by_group = Counter(), defaultdict(set)
    last = {}
    repeat_users, city_users = set(), set()
    transitions = Counter()
    repeats_same = repeats_available = 0
    previous = None
    rows = list(rows)
    complete = all(
        len(row) == 5 and isinstance(row[4], str) and row[4].strip() for row in rows
    )
    for row in reversed(rows):
        if len(row) not in (4, 5) or not all(isinstance(x, str) for x in row):
            raise ValueError
        at = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
        if not (start <= at < end) or (previous is not None and previous > at):
            raise ValueError
        previous = at
        question, reply, result = (v.strip() for v in row[1:4])
        if not question:
            raise ValueError
        owner = row[4].strip() if complete else ""
        counts["inputs"] += 1
        counts["replies"] += bool(reply)
        counts["results"] += bool(result)
        counts["empty"] += not (reply or result)
        repeated = False
        if owner:
            people.add(owner)
            pair = owner, question
            prior = last.get(pair)
            if prior and at - prior[0] <= timedelta(minutes=5):
                repeated = True
                counts["repeats"] += 1
                repeat_users.add(owner)
                if (
                    "等待选择城市" in result.splitlines()
                    and "等待选择城市" in prior[1].splitlines()
                ):
                    transitions["重复输入前后都有待选城"] += 1
                if result and prior[1]:
                    repeats_available += 1
                    repeats_same += int(result == prior[1])
            last[pair] = (at, result)
        labels = set()
        for line in result.splitlines():
            name, sep, _ = line.partition("：")
            if sep and name in SECTIONS:
                labels.add(SECTIONS[name])
            if line in FLAGS:
                labels.add(FLAGS[line])
        sections.update(labels)
        if "待选城" in labels:
            if owner:
                city_users.add(owner)
            if "实物" in labels:
                transitions["待选城且有实际单品"] += 1
        if "实物" in labels and "提醒" in labels:
            transitions["提醒且有实际单品"] += 1
        terms = concepts(question)
        if terms == "未覆盖":
            transitions["输入无可显示概念"] += 1
        key = (terms, concepts(reply), project(result), repeated if complete else None)
        groups[key] += 1
        if owner:
            by_group[key].add(owner)

    if not complete:
        transitions["重复输入前后都有待选城"] = None
    metrics = {key: counts[key] for key in ("inputs", "replies", "results", "empty")}
    metrics["owners"] = len(people) if complete else None
    metrics["repeats"] = counts["repeats"] if complete else None
    ordered = sorted(
        groups, key=lambda k: (not k[-1], k[1:3] != ("空", "空"), -groups[k], k)
    )
    lo = (page - 1) * PAGE
    if page < 1 or (page > 1 and lo >= len(ordered)):
        raise ValueError
    return {
        "metrics": metrics,
        "结果标记条数_可重叠": dict(sections),
        "重复对中两次均有结果": repeats_available if complete else None,
        "其中结果文本相同": repeats_same if complete else None,
        "重复输入涉及人数": len(repeat_users) if complete else None,
        "待选城涉及人数": len(city_users) if complete else None,
        "补充计数": dict(transitions),
        "分组数": len(groups),
        "当前页": page,
        "总页数": (len(groups) + PAGE - 1) // PAGE,
        "列": [
            "条数",
            "组内人数",
            "同账号前5分钟有相同输入",
            "输入概念",
            "首次回复概念",
            "结果概念",
        ],
        "概念组": [
            [groups[k], len(by_group[k]) if complete else None, k[-1], *k[:3]]
            for k in ordered[lo : lo + PAGE]
        ],
    }


def collect(start, end, page):
    routing = runpy.run_path(str(Path(__file__).with_name("route.py")))
    data = routing["route"](market="domestic", environment="prod", source="prompts")
    if data["timezone"] != ZONE.key:
        raise ValueError
    folder = Path(data["guide"]).parent / "scripts"
    adapter = folder / "prompts.py"
    routing["check_private"](folder, directory=True)
    routing["check_private"](adapter)
    source = runpy.run_path(str(adapter))
    return aggregate(source["iter_window"](start, end), start, end, page)


def main(argv=None):
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    args.add_argument(
        "--end", help="已结束的北京时间 YYYY-MM-DDT08:00 或 YYYY-MM-DDT22:00"
    )
    args.add_argument("--page", default=1, type=int)
    args.add_argument("--query", action="store_true")
    opts = args.parse_args(argv)
    try:
        start, end = window(datetime.now(ZONE), opts.end)
    except ValueError:
        print('{"status":"invalid"}')
        return 2
    result = {
        "start": start.isoformat(timespec="minutes"),
        "end": end.isoformat(timespec="minutes"),
        "market": "domestic",
        "environment": "prod",
        "timezone": ZONE.key,
        "status": "offline",
    }
    if opts.query:
        try:
            with (
                open(os.devnull, "w") as sink,
                redirect_stdout(sink),
                redirect_stderr(sink),
            ):
                safe = collect(start, end, opts.page)
            result.update(status="ok", **safe)
        except Exception:  # noqa: BLE001 - suppress private file paths, payloads and credentials
            result.update(status="unavailable", metrics=None)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] == "unavailable")


if __name__ == "__main__":
    sys.exit(main())

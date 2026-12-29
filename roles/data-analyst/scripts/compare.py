"""用已脱敏的分子和分母计算百分比及两期的百分点变化。"""

import argparse
import json
from decimal import ROUND_HALF_UP, Decimal, localcontext


def _percent(numerator, denominator, *, change=False):
    if not denominator:
        return "—"
    # Preserve differences close to a rounding boundary even for large counts.
    with localcontext() as context:
        context.prec = max(28, Decimal(denominator).adjusted() + 12)
        value = (Decimal(numerator * 100) / denominator).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    if change:
        return f"{value:+.2f}" if value else "0.00"
    return f"{value:.2f}%"


def _period(numerator, denominator):
    if (
        type(numerator) is not int
        or type(denominator) is not int
        or not 0 <= numerator <= denominator
    ):
        raise ValueError("请提供非负整数计数，分子不能大于分母")
    return {
        "numerator": numerator,
        "denominator": denominator,
        "percentage": _percent(numerator, denominator),
    }


def compare(current, previous=None):
    result = {"current": _period(*current)}
    if previous is not None:
        result["previous"] = _period(*previous)
        n, d = current
        old_n, old_d = previous
        # Subtract the exact fractions before converting to percentage points.
        result.update(
            numerator_change=n - old_n,
            denominator_change=d - old_d,
            change_pp=_percent(n * old_d - old_n * d, d * old_d, change=True),
        )
    return result


def _count(value):
    if not value.isascii() or not value.isdecimal():
        raise argparse.ArgumentTypeError("计数须为非负整数")
    return int(value)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--current",
        required=True,
        nargs=2,
        type=_count,
        metavar=("N", "D"),
        help="本期分子与分母",
    )
    parser.add_argument(
        "--previous",
        nargs=2,
        type=_count,
        metavar=("N", "D"),
        help="上期分子与分母，变化量按本期减上期计算",
    )
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.current, args.previous), ensure_ascii=False))
    except ValueError as error:
        parser.error(str(error))

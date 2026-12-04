#!/usr/bin/env python3
"""Read a project's own words for its variants, so the engine does not have to know them.

Grouping states by geometry is an engine job: two states with the same silhouette are one thing to
tune, whoever shipped them. Naming them is not - "pose=ground_stack" reading as a phrase, or a
style value belonging to a stack pattern, is knowledge about one project's content. That lives in
artwork/index/variant_labels.json; this module only interprets it. A block without an entry gets
no label here and the caller falls back to name=value.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_CACHE: dict[Path, dict] = {}


def path_for(root: Path) -> Path:
    return Path(root) / "artwork" / "index" / "variant_labels.json"


def specs(root: Path) -> dict:
    """block id -> naming rule. Missing file is empty, not an error: a new project starts blank."""
    path = path_for(root)
    if path not in _CACHE:
        data = {}
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8")).get("blocks") or {}
        _CACHE[path] = data
    return _CACHE[path]


def spec_for(root: Path, block: str) -> dict | None:
    return specs(root).get(block)


def words(root: Path) -> dict:
    """项目自己的通用措辞表（props=逐属性，order=顺序），没有 blocks 条目的方块用它。"""
    path = path_for(root)
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("words") or {}
    except (OSError, json.JSONDecodeError):
        return {}


def generic_label(states: list[str], table: dict, only: set[str] | None = None,
                  skip: set[str] | None = None) -> str | None:
    """按通用措辞把一组状态的属性念出来；表里没写的属性不出现。

    only 限定只念这几样属性：同一副骨架的两种外观只差 level，念 "level=0" 就够了，
    再把 attach/facing/mode 重复一遍只会把选择器撑长。skip 相反：这些属性交给"外观"
选择器去说，行名里不再重复（行的名字只说骨架："挂件" 而不是 "挂件 · 熄灭/1–12 级"）。
    """
    if not table or not states:
        return None
    props = _props(states)
    if only is not None:
        props = {name: values for name, values in props.items() if name in only}
    if skip:
        props = {name: values for name, values in props.items() if name not in skip}
    parts = []
    for name in table.get("order") or sorted(props):
        if name not in props:
            continue
        rule = (table.get("props") or {}).get(name)
        if not rule:
            continue
        text = _part_text(props[name], rule)
        if text:
            parts.append(text)
    if not parts:
        return None
    return (table.get("join") or " · ").join(parts)


def merge_same_label(spec: dict | None) -> bool:
    """Whether two groups that end up with the same label are one look (merge) or two (number them)."""
    if not spec:
        return False
    rule = spec.get("stack") or spec.get("ordered") or {}
    return bool(rule.get("merge_same_label"))


def _props(states: list[str]) -> dict[str, set[str]]:
    props: dict[str, set[str]] = {}
    for state in states:
        for part in state.split(","):
            name, _, value = part.partition("=")
            if name:
                props.setdefault(name, set()).add(value)
    return props


def label_for(states: list[str], spec: dict | None) -> str | None:
    """The project's label for this group of states, or None to let the caller use a generic one."""
    if not spec or not states:
        return None
    stack = spec.get("stack")
    if stack:
        return _stack_label(states, stack)
    ordered = spec.get("ordered")
    if ordered:
        return _ordered_label(_props(states), ordered)
    return None


def _stack_label(states: list[str], rule: dict) -> str | None:
    family_prop = rule.get("family_prop", "")
    families = rule.get("families") or {}
    open_suffix = rule.get("open_suffix", "open")
    single_suffix = rule.get("single_suffix", "single")
    count_prop = rule.get("count_prop", "count")
    seen, counts, opens = set(), set(), set()
    for state in states:
        props = {}
        for part in state.split(","):
            name, _, value = part.partition("=")
            if name:
                props[name] = value
        value = props.get(family_prop)
        if not value:
            return None
        family = value.split("_")[0]
        # 打开的形态可能没有第二个词（"open" 而不是 "ground_open"），先判它再看家族表。
        if value.endswith(open_suffix):
            opens.add(family)
            continue
        if family not in families:
            return None
        seen.add(family)
        if value.endswith(single_suffix):
            counts.add(1)
        else:
            counts.add(int(props.get(count_prop, "1") or 1))
    if opens and seen:
        return None      # 一组里同时有打开的与合着的，交给调用方的通用写法
    if opens:
        # 打开的样子也要能区分朝向：它们的碰撞形状不同，合成一个名字就把方块类里的区别抹掉了。
        template = rule.get("open_template")
        if template:
            names = "/".join(families.get(family, family) for family in sorted(opens))
            return str(template).format(family=names)
        return rule.get("open_label") or None
    if len(seen) != 1 or not counts:
        return None
    template = rule.get("label_template") or "{family} {count} {unit}"
    return template.format(family=families[seen.pop()], count=max(counts),
                           unit=rule.get("count_unit") or "")


def _ordered_label(props: dict[str, set[str]], rule: dict) -> str | None:
    parts = []
    for part in rule.get("parts") or []:
        values = props.get(part.get("prop") or "")
        if not values:
            if part.get("required"):
                return None
            continue
        text = _part_text(values, part)
        if text:
            parts.append(text)
    if not parts:
        return None
    return (rule.get("join") or " · ").join(parts)


def _part_text(values: set[str], part: dict) -> str:
    # blockstate 里允许把多个值写成一个键（"length": "2|3|…|16"）；念之前先拆开。
    if any("|" in value for value in values):
        values = {single for value in values for single in value.split("|")}
    labels = part.get("labels") or {}
    order = part.get("order") or []
    if labels or order:
        ordered = [v for v in order if v in values] if order else sorted(values)
        # 一列数字（亮度 1..12）不该念成 "1/10/11/12/2…"：有 range_template 时折成区间。
        if part.get("range_template") and len(ordered) > 1 and all(v.isdigit() for v in ordered):
            numbers = sorted(ordered, key=int)
            labelled = [v for v in numbers if v in labels]
            if not labelled:
                return str(part["range_template"]).format(first=numbers[0], last=numbers[-1])
        shown = [labels.get(v, v) for v in ordered]
        all_label = part.get("all_label")
        # "各朝向 / 各组合"只在整组覆盖了声明的全部取值时才说：两个值说"各朝向"会把
        # 没画的朝向也算进去，也把 ordered 规则的"2 kinds"变成"EVERY"。
        if all_label and order and len(ordered) == len(set(order)) and set(ordered) <= set(order):
            return all_label
        limit = part.get("max_values")
        if limit and len(shown) > limit:
            if part.get("many_template"):
                return str(part["many_template"]).format(n=len(shown))
            return (part.get("join") or "/").join(shown[:limit]) + "…"
        # 枚举表只写了部分值（level 只写了 0=熄灭）时，剩下的值仍有 single_template 可念。
        if len(shown) == 1 and part.get("single_template") and shown[0] == ordered[0]:
            return str(part["single_template"]).format(v=shown[0])
        return (part.get("join") or "/").join(shown)
    patterns = part.get("patterns") or []
    if patterns:
        mapped = sorted({_pattern_text(value, patterns) or value for value in values})
        limit = part.get("max_values")
        if limit and len(mapped) > limit:
            return (part.get("join") or "/").join(mapped[:limit]) + "…"
        return (part.get("join") or "/").join(mapped)
    if part.get("single_template"):
        numbers = sorted(values, key=lambda v: int(v) if v.isdigit() else 0)
        if len(numbers) == 1:
            return str(part["single_template"]).format(v=numbers[0])
        if part.get("range_template") and len(numbers) > 1:
            return str(part["range_template"]).format(first=numbers[0], last=numbers[-1])
        return str(part["single_template"]).format(v="/".join(numbers))
    if "when_value" in part:
        return part.get("label") or "" if values == {part["when_value"]} else ""
    return part.get("label") or ""


def _pattern_text(value: str, patterns: list[dict]) -> str | None:
    for pattern in patterns:
        match = re.match(pattern.get("regex") or "", value)
        if not match:
            continue
        args = list(match.groups())
        value_labels = pattern.get("value_labels") or {}
        if value_labels:
            args = [value_labels.get(arg, arg) for arg in args]
        if pattern.get("upper"):
            args = [arg.upper() for arg in args]
        # {1} 指第一个捕获组；补一个空位让下标从 1 开始
        return str(pattern.get("template") or "").format(*([""] + args))
    return None

# -*- coding: utf-8 -*-
"""全局.md 的读写（看板用）—— 2026-12-13

职责：只做「读结构化数据」和「三个受控写入」：
  · toggle(kind, idx)        本周三件 / 在等 的打勾
  · add_note(kind, idx|name, text)   往事项下追加一行进度（自动加日期）
  · mark_project_next_done(name)     项目「下一动作」勾完 → stage=待补下一步

★ 原则：
  1) 只追加，不改旧行（toggle 只改 [ ] 里的一个字符）
  2) 每次都重读磁盘再写（防 Obsidian 里手改被覆盖）
  3) 写完读回校验，不一致返回 False —— 不报假绿
"""
import datetime
import os
import re

ITEM_RE = re.compile(r'^(\s*)- \[( |x|X)\] (.*)$')


def _now():
    return datetime.datetime.now()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _section_bounds(lines, title):
    """返回 (start, end) —— ## title 到下一个 ## 之间（不含）"""
    start = None
    for i, l in enumerate(lines):
        if l.strip().startswith("## ") and title in l:
            start = i
            break
    if start is None:
        return None, None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip().startswith("## "):
            end = i
            break
    return start, end


def parse_items(text, title):
    """解析一段 checkbox 列表 → [{text, done, descs:[str], notes:[str], line}]

    ★ 2026-12-13 区分两类子行（很重要）：
      · descs = 说明行（判据／价格／要解决的问题…，不带日期）→ 只读展示
      · notes = 进度行（以 MM-DD 开头，是「记一笔」写进来的）→ 可编辑
      混在一起会出现"编辑进度结果把判据改掉了"（实测踩过）。
    """
    lines = text.split("\n")
    s, e = _section_bounds(lines, title)
    if s is None:
        return []
    items = []
    for i in range(s + 1, e):
        raw = lines[i]
        m = ITEM_RE.match(raw)
        if m:
            _t = re.sub(r"\*\*", "", m.group(3).strip())
            items.append({"text": _t, "done": m.group(2).lower() == "x",
                          "descs": [], "notes": [], "line": i})
        elif items and raw.strip() and not raw.strip().startswith((">", "#", "---")):
            row = raw.strip().lstrip("·").strip()
            if not row:
                continue
            if re.match(r"^\d\d-\d\d\s", row):
                items[-1]["notes"].append(row)
            else:
                items[-1]["descs"].append(row)
    return items


def parse_project_notes(text):
    """解析「## 项目进度记录」→ {项目名: [行]}"""
    lines = text.split("\n")
    s, e = _section_bounds(lines, "项目进度记录")
    out = {}
    if s is None:
        return out
    cur = None
    for i in range(s + 1, e):
        l = lines[i].rstrip()
        if l.startswith("### "):
            cur = l[4:].strip()
            out.setdefault(cur, [])
        elif cur and l.strip().startswith("- "):
            out[cur].append(l.strip()[2:].strip())
    return out


def read_all(path):
    text = read(path)
    week = parse_items(text, "本周三件")
    waiting = parse_items(text, "在等")
    notes = parse_project_notes(text)
    return {"week": week, "waiting": waiting, "notes": notes}


def _write(path, lines):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(lines))
    os.replace(tmp, path)


def toggle(path, kind, idx):
    """kind: 'week' | 'waiting'；idx: 事项序号（0 基）"""
    title = "本周三件" if kind == "week" else "在等"
    lines = read(path).split("\n")
    items = parse_items("\n".join(lines), title)
    if idx < 0 or idx >= len(items):
        return False, "序号越界：%d / %d 条" % (idx, len(items))
    i = items[idx]["line"]
    new_done = not items[idx]["done"]
    lines[i] = lines[i].replace("- [ ]", "- [x]") if new_done else lines[i].replace("- [x]", "- [ ]").replace("- [X]", "- [ ]")
    _write(path, lines)
    # 读回校验
    again = parse_items(read(path), title)
    if idx < len(again) and again[idx]["done"] == new_done:
        return True, "ok"
    return False, "写回后校验不一致"


def add_note(path, kind, idx_or_name, content):
    """kind: 'week'|'waiting' 时 idx_or_name 是序号；'project' 时是项目名"""
    content = (content or "").strip().replace("\n", " ")[:200]
    if not content:
        return False, "内容为空"
    stamp = _now().strftime("%m-%d")
    # ★ 2026-12-13 防抖：同一条目当天写了完全相同的内容 → 跳过（防连点/防自动重试造成几百条重复）
    _cur = read_all(path)
    _existing = []
    if kind in ("week", "waiting"):
        _arr = _cur.get(kind) or []
        try:
            _it = _arr[int(idx_or_name)]
            _existing = _it.get("notes") or []
        except Exception:
            _existing = []
    else:
        _existing = (_cur.get("notes") or {}).get(str(idx_or_name)) or []
    if (stamp + " " + content) in _existing:
        return True, "重复内容，已跳过"
    lines = read(path).split("\n")

    if kind in ("week", "waiting"):
        title = "本周三件" if kind == "week" else "在等"
        items = parse_items("\n".join(lines), title)
        idx = int(idx_or_name)
        if idx < 0 or idx >= len(items):
            return False, "序号越界"
        # 找到该事项的最后一行（含已有子行）
        base = items[idx]["line"]
        end = base + 1
        while end < len(lines) and lines[end].strip() and not ITEM_RE.match(lines[end]) and not lines[end].startswith("## "):
            end += 1
        lines.insert(end, "      · %s %s" % (stamp, content))
    else:
        name = str(idx_or_name)
        s, e = _section_bounds(lines, "项目进度记录")
        if s is None:
            return False, "缺「## 项目进度记录」段"
        head = None
        # ★ 2026-12-13：卡片上的项目名可能是简称（AI交流小组），而记录小节是全名（AI交流小组@WorkBuddy）
        #   不做模糊匹配会新建一个分裂的小节 —— 先找同名，再找「去 @后缀 后相同」的
        def _norm(x):
            return re.sub(r"@.*$", "", str(x)).strip()
        for i in range(s + 1, e):
            if lines[i].strip() == "### " + name:
                head = i
                break
        if head is None:
            for i in range(s + 1, e):
                if lines[i].startswith("### ") and _norm(lines[i][4:]) == _norm(name):
                    head = i
                    name = lines[i][4:].strip()
                    break
        if head is None:  # 新建小节
            lines.insert(e, "")
            lines.insert(e + 1, "### " + name)
            lines.insert(e + 2, "- %s %s" % (stamp, content))
        else:
            end = head + 1
            while end < len(lines) and not lines[end].startswith("### ") and not lines[end].startswith("## "):
                end += 1
            while end - 1 > head and not lines[end - 1].strip():
                end -= 1
            lines.insert(end, "- %s %s" % (stamp, content))

    _write(path, lines)
    if content in read(path):
        return True, "ok"
    return False, "写回后校验不一致"


def mark_project_next_done(path, name):
    """项目「下一动作」勾完 → stage 改成「待补下一步」（表格行替换）"""
    lines = read(path).split("\n")
    s, e = _section_bounds(lines, "项目")
    if s is None:
        return False, "缺「## 项目」表"
    for i in range(s, e):
        if not lines[i].strip().startswith("|"):
            continue
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        if len(cells) >= 6 and cells[0] == name:
            cells[1] = "待补下一步"
            lines[i] = "| " + " | ".join(cells) + " |"
            _write(path, lines)
            return ("待补下一步" in read(path)), "ok"
    return False, "表里找不到该项目：%s" % name


def _note_lines(lines, kind, target):
    """返回某事项/项目下「进度行」在 lines 里的行号列表（按显示顺序）"""
    if kind in ("week", "waiting"):
        title = "本周三件" if kind == "week" else "在等"
        items = parse_items("\n".join(lines), title)
        idx = int(target)
        if idx < 0 or idx >= len(items):
            return []
        base = items[idx]["line"]
        out = []
        i = base + 1
        while i < len(lines) and lines[i].strip() and not ITEM_RE.match(lines[i]) and not lines[i].startswith("## "):
            row = lines[i].strip().lstrip("·").strip()
            if re.match(r"^\d\d-\d\d\s", row):
                out.append(i)
            i += 1
        return out
    name = str(target)
    s, e = _section_bounds(lines, "项目进度记录")
    if s is None:
        return []
    head = None
    for i in range(s + 1, e):
        if lines[i].strip() == "### " + name:
            head = i
            break
    if head is None:
        return []
    out = []
    i = head + 1
    while i < len(lines) and not lines[i].startswith("### ") and not lines[i].startswith("## "):
        if lines[i].strip().startswith("- "):
            out.append(i)
        i += 1
    return out


def update_note(path, kind, target, idx, new_text):
    """改一条已记录的进度（保留原日期前缀，只换正文）"""
    new_text = (new_text or "").strip().replace("\n", " ")[:200]
    if not new_text:
        return False, "内容为空"
    lines = read(path).split("\n")
    ls = _note_lines(lines, kind, target)
    if idx < 0 or idx >= len(ls):
        return False, "这条记录找不到（序号越界 %d / %d）" % (idx, len(ls))
    li = ls[idx]
    m = re.match(r"^(\s*[-·]\s*)(\d\d-\d\d)?\s*(.*)$", lines[li])
    if not m:
        return False, "这行格式认不出来"
    prefix, stamp = m.group(1), m.group(2)
    lines[li] = prefix + ((stamp + " ") if stamp else "") + new_text
    _write(path, lines)
    return (new_text in read(path)), "ok"

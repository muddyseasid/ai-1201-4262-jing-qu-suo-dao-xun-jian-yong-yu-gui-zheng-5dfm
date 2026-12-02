"""否定作用域的纯文本解析。

否定只作用于被点名的故障词：作用域在句中标点或转折词处结束，
不会跨过转折影响后文的真实故障。该模块只做文本判定，不读取任何
台账策略，方便在召回前与卡片裁决阶段共用同一份作用域结论。
"""

import re

from ..schema import phrase

# 转折词本身开启一个新的话头，否定标记到这里即告失效。
TRANSITIONS = ('但是', '然而', '不过', '可是', '但', '却',
               'but', 'however', 'yet', 'though', 'although')
PUNCTUATION = '，,。;；:：!?！？'
_TOKEN = re.compile(r'[^\W_]+|[，,。;；:：!?！？]')


def _transition_at(text, start):
    """返回 start 处命中的转折词长度，未命中返回 0。长词优先，避免「但是」被「但」截断。"""
    for word in sorted(TRANSITIONS, key=len, reverse=True):
        if text.startswith(word, start):
            return len(word)
    return 0


def tokenize(query):
    """把口述切为带字符位置的词元，转折词单独成词以便切断作用域。"""
    normalized = phrase(query)
    tokens = []
    for match in _TOKEN.finditer(normalized):
        if match.group(0) in PUNCTUATION:
            tokens.append((match.group(0), match.start(), match.end()))
            continue
        cursor = match.start()
        while cursor < match.end():
            length = _transition_at(normalized, cursor)
            if length:
                tokens.append((normalized[cursor:cursor + length], cursor, cursor + length))
                cursor += length
                continue
            step = cursor + 1
            while step < match.end() and not _transition_at(normalized, step):
                step += 1
            tokens.append((normalized[cursor:step], cursor, step))
            cursor = step
    return normalized, tokens


def _attached_label(atom, markers, labels):
    """处理「无振动」「线路无振动」这类否定词与故障词粘连的词元。

    定位词元内最后一个否定标记，若其后紧跟被点名的故障词则返回该故障词；
    否定标记与故障词之间隔着其他文字（如「无温差振动」）不算粘连。
    """
    hit = None
    for marker in markers:
        position = atom.rfind(marker)
        if position < 0:
            continue
        tail = atom[position + len(marker):]
        for label in sorted(labels, key=len, reverse=True):
            if tail == label or tail.startswith(label):
                candidate = (position, marker, label)
                if hit is None or candidate[:2] > hit[:2]:
                    hit = candidate
    return None if hit is None else hit[2]


def detect_negations(query, markers, labels, distance):
    """返回 (被否定的故障词集合, 否定片段的词元下标集合)。

    规则：
    - 否定标记后 ``distance`` 个词元内点名的故障词被否定；
    - 句中标点或转折词立即结束当前作用域，后文的同名故障词保持肯定；
    - 否定词与故障词粘连（如「无振动」）按一个片段处理。
    """
    normalized, tokens = tokenize(query)
    marker_set = set(markers)
    label_set = set(labels)
    negatives = set()
    blocked = set()
    marker_at = None
    for index, (atom, _, _) in enumerate(tokens):
        if atom in PUNCTUATION or atom in TRANSITIONS:
            marker_at = None
            continue
        attached = _attached_label(atom, marker_set, label_set)
        if attached is not None:
            negatives.add(attached)
            blocked.add(index)
            marker_at = None
            continue
        if atom in marker_set:
            marker_at = index
            continue
        if marker_at is not None and index - marker_at <= distance and atom in label_set:
            negatives.add(atom)
            blocked.update((marker_at, index))
            marker_at = None
    return negatives, blocked


def scoped_negations(query, markers, labels, distance):
    """保留旧调用方的纯集合接口。"""
    negatives, _ = detect_negations(query, markers, labels, distance)
    return negatives


def neutral_terms(query, markers, labels, distance):
    """摘除否定片段后剩余的检索词元，供召回与排位使用。

    否定标记与被点名故障词（含「无振动」粘连形式）整段剔除；转折词
    不是故障词，同样不进入召回。转折后的肯定词原样保留，位次不被改写。
    """
    normalized, tokens = tokenize(query)
    _, blocked = detect_negations(normalized, markers, labels, distance)
    drop = set(markers) | set(TRANSITIONS)
    kept = [atom for index, (atom, _, _) in enumerate(tokens)
            if atom not in PUNCTUATION and atom not in drop and index not in blocked]
    return tuple(dict.fromkeys(kept))


def filter_recall_terms(fault_terms, query, markers, labels, distance):
    """从既有检索词元中摘除落在否定作用域内的词。

    词典扩展产生的词元（不在口述原文中）原样保留；口述词元按作用域
    词元做精确或包含匹配——中文整段粘连（如「无振动但是磨耗明显」）时，
    只有覆盖否定片段的词元被摘除，转折后的真实故障词与扩展词不受影响。
    单独的否定标记只做精确匹配，避免「无」误伤「无条件」等正常词。
    """
    normalized, tokens = tokenize(query)
    _, blocked = detect_negations(normalized, markers, labels, distance)
    exact = set(TRANSITIONS) | set(markers)
    spans = [tokens[index][0] for index in sorted(blocked)]
    cleaned = []
    for term in fault_terms:
        if term not in normalized:
            cleaned.append(term)  # 词条别名扩展，非口述原文，保留
            continue
        if term in exact or any(span and span in term for span in spans if len(span) >= 2):
            continue
        cleaned.append(term)
    return tuple(dict.fromkeys(cleaned))

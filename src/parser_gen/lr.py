"""Canonical LR(1) over a CFG with named reduction actions."""
from collections import defaultdict, deque
from dataclasses import dataclass
import warnings

EOF = "EOF"
AUG = "@start"


@dataclass(frozen=True)
class Rule:
    lhs: str
    rhs: tuple[str, ...]
    action: str


def grammar(source: str):
    """Read one production per line. Empty RHS is written as ε."""
    rules = []
    shift = set()
    start = None
    for line_no, line in enumerate(source.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        words = line.split()
        if len(words) == 2 and words[0] == "%start" and start is None:
            start = words[1]
            continue
        if len(words) == 2 and words[0] == "%shift":
            shift.add(words[1])
            continue
        production, sep, action = line.partition("=>")
        lhs, arrow, rhs = production.partition("->")
        lhs, rhs, action = lhs.strip(), tuple(rhs.split()), action.strip()
        if not arrow or len(lhs.split()) != 1 or lhs in (EOF, AUG, "ε") or not rhs:
            raise ValueError(f"第 {line_no} 行：产生式应为 LHS -> RHS")
        if (sep and len(action.split()) != 1) or EOF in rhs or AUG in rhs:
            raise ValueError(f"第 {line_no} 行：非法动作或保留符号")
        if "ε" in rhs and rhs != ("ε",):
            raise ValueError(f"第 {line_no} 行：ε 必须单独出现")
        rules.append(Rule(lhs, () if rhs == ("ε",) else rhs, action or "pass"))
    nonterms = {r.lhs for r in rules}
    if not rules or (start is not None and start not in nonterms):
        raise ValueError("未定义开始符号")
    if len({(r.lhs,r.rhs) for r in rules}) != len(rules):
        raise ValueError("文法包含重复产生式")
    terminals = {x for r in rules for x in r.rhs} - nonterms
    if shift - terminals:
        raise ValueError("%shift 只能指定已定义终结符")
    return [Rule(AUG, (start or rules[0].lhs,), "pass"), *rules], shift


def first_sequence(symbols, first, nullable):
    """FIRST(sequence) without ε; separately return whether it can vanish."""
    result = set()
    for x in symbols:
        result.update(first.get(x, {x}))
        if x not in nullable:
            return result, False
    return result, True


def sets(rules):
    first = {r.lhs: set() for r in rules}
    nullable = set()
    while True:
        before = sum(map(len, first.values())) + len(nullable)
        for r in rules:
            beginnings, empty = first_sequence(r.rhs, first, nullable)
            first[r.lhs].update(beginnings)
            if empty:
                nullable.add(r.lhs)
        if before == sum(map(len, first.values())) + len(nullable):
            break
    follow = {x: set() for x in first}
    follow[AUG].add(EOF)
    while True:
        before = sum(map(len, follow.values()))
        for r in rules:
            for i, x in enumerate(r.rhs):
                if x not in follow:
                    continue
                suffix, empty = first_sequence(r.rhs[i+1:], first, nullable)
                follow[x].update(suffix)
                if empty:
                    follow[x].update(follow[r.lhs])
        if before == sum(map(len, follow.values())):
            return first, nullable, follow


def tables(rules, prefer_shift):
    """Item is (rule number, dot offset, one terminal of lookahead)."""
    first, nullable, follow = sets(rules)
    by_lhs = defaultdict(list)
    for i, rule in enumerate(rules):
        by_lhs[rule.lhs].append(i)

    def closure(seed):
        result = set(seed)
        work = deque(result)
        while work:
            i, dot, look = work.popleft()
            tail = rules[i].rhs[dot:]
            if tail and tail[0] in by_lhs:
                starts, _ = first_sequence((*tail[1:], look), first, nullable)
                for j in by_lhs[tail[0]]:
                    for terminal in starts:
                        item = (j, 0, terminal)
                        if item not in result:
                            result.add(item)
                            work.append(item)
        return frozenset(result)

    initial = closure([(0, 0, EOF)])
    states, ids = [initial], {initial: 0}
    action, goto, conflicts = {}, {}, []
    for sid, state in enumerate(states):
        outgoing, candidates = defaultdict(set), defaultdict(set)
        for i, dot, look in sorted(state):
            rule = rules[i]
            if dot < len(rule.rhs):
                outgoing[rule.rhs[dot]].add((i, dot+1, look))
            else:
                candidates[look].add(("accept", 0) if i == 0 else ("reduce", i))
        for symbol, seed in sorted(outgoing.items()):
            target = closure(seed)
            if target not in ids:
                ids[target] = len(states)
                states.append(target)
            if symbol in by_lhs:
                goto[sid, symbol] = ids[target]
            else:
                candidates[symbol].add(("shift", ids[target]))
        for symbol, choices in sorted(candidates.items()):
            options = sorted(choices)
            chosen = options[0]
            if len(options) > 1:
                shift = [o for o in options if o[0] == "shift"]
                expected = symbol in prefer_shift and len(options) == 2 and {
                    k for k, _ in options
                } == {"shift", "reduce"}
                if shift:
                    chosen = shift[0]
                record = dict(state=sid, terminal=symbol, actions=options,
                              chosen=chosen, expected=expected)
                conflicts.append(record)
                if not expected:
                    warnings.warn(f"LR(1) 非预期冲突：{record}", stacklevel=2)
            action[sid, symbol] = chosen
    return action, goto, states, first, nullable, follow, conflicts

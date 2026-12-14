"""Driver template: copied with generated tables, no generator import at runtime."""
from collections import deque
import sys
from pathlib import Path

if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[2]
    if (project_root / "src" / "common").is_dir():
        sys.path.insert(0, str(project_root))

from src.common.ast_nodes import ASTNode
from src.common.errors import ParserError

def reduce_value(action, rhs):
    """Reduce a production using its named AST action, not its rule number."""
    if action == "pass": return rhs[0] if len(rhs) == 1 else tuple(rhs)
    if action == "empty": return deque()
    if action == "cons":
        rhs[1].appendleft(rhs[0])
        return rhs[1]
    if action == "middle": return rhs[1]

    def node(kind, at, **fields):
        return ASTNode(kind, at.line if at else 1, at.col if at else 1, fields)

    if action == "program":
        statements = list(rhs[0])
        return node("Program", statements[0] if statements else None, statements=statements)
    if action == "block": return node("CompoundStmt", rhs[0], statements=list(rhs[1]))
    if action == "decl":
        return node("VarDecl", rhs[0], name=rhs[1].value, init=rhs[3] if len(rhs)==5 else None)
    if action == "assign": return node("AssignStmt", rhs[0], name=rhs[0].value, value=rhs[2])
    if action == "if":
        return node("IfStmt", rhs[0], cond=rhs[2], then_stmt=rhs[4],
                    else_stmt=rhs[6] if len(rhs)==7 else None)
    if action == "while": return node("WhileStmt", rhs[0], cond=rhs[2], body=rhs[4])
    if action == "read": return node("ReadStmt", rhs[0], name=rhs[2].value)
    if action == "write": return node("WriteStmt", rhs[0], value=rhs[2])
    if action in ("binary", "relation"):
        kind = "BinaryExpr" if action == "binary" else "RelExpr"
        return node(kind, rhs[1], op=rhs[1].value, left=rhs[0], right=rhs[2])
    if action == "ident": return node("Ident", rhs[0], name=rhs[0].value)
    if action == "number": return node("Number", rhs[0], value=int(rhs[0].value))
    raise ValueError(f"未知归约动作：{action}")


def parse_table(tokens, rules, action, goto, reducer=reduce_value):
    """One state per stack edge; shift consumes input, reduction follows GOTO."""
    from src.common.token import Token

    states, values = [0], []
    tokens = [Token.from_dict(t) if isinstance(t, dict) else t for t in tokens]
    if not tokens or tokens[-1].type != "EOF":
        last = tokens[-1] if tokens else None
        raise ParserError("Token 流缺少 EOF", last.line if last else 1, last.col if last else 1)
    for token in tokens[:-1]:
        if token.type == "EOF":
            raise ParserError("EOF 后仍有 Token", token.line, token.col)
    cursor = 0
    while True:
        token = tokens[cursor]
        cmd = action.get((states[-1], token.type))
        if cmd is None:
            expected = sorted(symbol for sid, symbol in action if sid == states[-1])
            raise ParserError(f"遇到 {token.value!r}，期望：{', '.join(expected)}",
                              token.line, token.col)
        kind, data = cmd
        if kind == "accept":
            return values[-1]
        if kind == "shift":
            values.append(token)
            states.append(data)
            cursor += 1
            continue
        lhs, length, semantic_action = rules[data]
        rhs = values[-length:] if length else []
        if length:
            del values[-length:]
            del states[-length:]
        values.append(reducer(semantic_action, rhs))
        states.append(goto[states[-1], lhs])


def cli_main(parser):
    """Read A's token JSON and print or export B's AST JSON."""
    import argparse
    import json

    cli = argparse.ArgumentParser(description="Parse mini-C token JSON")
    cli.add_argument("tokens", type=Path)
    cli.add_argument("-o", "--out", type=Path)
    args = cli.parse_args()
    try:
        tokens = json.loads(args.tokens.read_text(encoding="utf-8"))
        node = parser(tokens)
        ast = json.dumps(node.to_dict(), ensure_ascii=False, indent=2) + "\n"
        if args.out:
            args.out.write_text(ast, encoding="utf-8")
        else:
            print(ast, end="")
    except (ParserError, OSError, ValueError, TypeError, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0

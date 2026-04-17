"""AST 定作用域、tokenize 定落点，只改函数内的名字绑定.

用法: python rename.py <文件> --lineno <行号> --old <旧名> --new <新名> [--apply]

缺省只列落点。docstring 与字符串常量不是 NAME token，故不在改动范围。
"""

from __future__ import annotations

import argparse
import ast
import io
import pathlib
import tokenize


def scope_at(tree: ast.AST, lineno: int) -> ast.FunctionDef | ast.AsyncFunctionDef:
    """包住所给行的最内层函数定义; 找不到即退错."""
    scopes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.lineno <= lineno <= (node.end_lineno or node.lineno)
    ]
    if not scopes:
        raise SystemExit(f"{lineno} 不在任何 def 内")
    return min(scopes, key=lambda node: node.lineno)


def bound_names(scope: ast.AST) -> set[str]:
    """该作用域里绑定的名字: 形参与赋值、for、except、导入的目标名.

    with 、match 、全局与非局部声明未计入；它们出现在待改名行内时，
    token 扫描仍会改到，但绑定清单会少报该项。
    """
    names = {
        arg.arg for arg in ast.walk(scope) if isinstance(arg, ast.arg) and arg.arg
    }
    for node in ast.walk(scope):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            targets = [node.target]
        elif isinstance(node, ast.NamedExpr):
            targets = [node.target]
        elif isinstance(node, ast.For | ast.AsyncFor):
            targets = [node.target]
        elif isinstance(node, ast.comprehension):
            targets = [node.target]
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names.update(
                (alias.asname or alias.name).split(".")[0] for alias in node.names
            )
        for target in targets:
            names.update(
                child.id
                for child in ast.walk(target)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Store | ast.Del)
            )
    return names


def keyword_call_sites(scope: ast.AST, name: str) -> list[ast.Call]:
    """本作用域里以 `name=` 作关键字实参的调用: 改它须同时改被调方."""
    return [
        call
        for call in ast.walk(scope)
        if isinstance(call, ast.Call) and any(kw.arg == name for kw in call.keywords)
    ]


def name_tokens(source: str, start: int, end: int, name: str) -> list[tuple[int, int]]:
    """[start, end] 行区间内取值恰为 name 的 NAME token 位置."""
    sites = []
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    for token in tokens:
        if token.start[0] < start:
            continue
        if token.start[0] > end:
            break
        if token.type == tokenize.NAME and token.string == name:
            sites.append(token.start)
    return sorted(set(sites))


def splice(source: str, sites: list[tuple[int, int]], old: str, new: str) -> str:
    """按偏移倒序替换, 使先前的改动不移动后续偏移."""
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    for row, column in sorted(sites, reverse=True):
        begin = offsets[row - 1] + column
        assert source[begin : begin + len(old)] == old, (row, column)
        source = source[:begin] + new + source[begin + len(old) :]
    return source


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument(
        "--lineno", type=int, required=True, help="定位作用域用的任意一行"
    )
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="缺省只列落点，加上此开关才写回",
    )
    args = parser.parse_args()

    path = pathlib.Path(args.path)
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    scope = scope_at(tree, args.lineno)
    end = scope.end_lineno or scope.lineno

    have = bound_names(scope)
    if args.old not in have:
        raise SystemExit(
            f"{scope.name}@{scope.lineno}: 没有名为 {args.old!r} 的绑定 "
            f"(现有 {sorted(have)})"
        )

    sites = name_tokens(source, scope.lineno, end, args.old)
    if not sites:
        raise SystemExit(f"{scope.name}@{scope.lineno}: 区间内无 {args.old!r}")

    print(f"{scope.name}@{scope.lineno}-{end}: {len(sites)} 处")
    for row, column in sites:
        print(f"  {path}:{row}:{column + 1}")
    for call in keyword_call_sites(scope, args.old):
        owner = getattr(call.func, "id", None) or getattr(call.func, "attr", "?")
        print(f"  警告 第 {call.lineno} 行 {owner}({args.old}=…): 关键字实参随改")

    if args.apply:
        path.write_text(splice(source, sites, args.old, args.new), encoding="utf-8")
        print(f"已应用 {len(sites)} 处")


if __name__ == "__main__":
    main()

"""扫根目录下每个函数作用域，列出长度不达阀的值绑定名.

用法: python candidates.py <根目录> [--max-length N]

循环与推导绑定不计入；下划线丢弃目标也不计入。
"""

from __future__ import annotations

import argparse
import ast
import pathlib


def split_bindings(scope: ast.AST) -> tuple[set[str], set[str]]:
    """该作用域的 (值绑定名, 循环或推导绑定名)."""
    values: set[str] = set()
    loops: set[str] = set()
    for node in ast.walk(scope):
        targets: list[ast.expr] = []
        bucket = values
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            targets, bucket = [node.target], values
        elif isinstance(node, ast.NamedExpr):
            targets, bucket = [node.target], values
        elif isinstance(node, ast.Lambda):
            args = node.args
            values.update(
                arg.arg
                for arg in list(args.args)
                + list(args.posonlyargs)
                + list(args.kwonlyargs)
                + [args.vararg, args.kwarg]
                if arg and arg.arg
            )
        elif isinstance(node, ast.ExceptHandler) and node.name:
            values.add(node.name)
        elif isinstance(node, ast.For | ast.AsyncFor):
            targets, bucket = [node.target], loops
        elif isinstance(node, ast.comprehension):
            targets, bucket = [node.target], loops
        else:
            continue
        for target in targets:
            bucket.update(
                child.id
                for child in ast.walk(target)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Store | ast.Del)
            )
    return values, loops


# 下划线是丢弃目标，不入候选。
DISCARDED = {"_"}
SKIPPED_DIRS = {".git", ".venv", "__pycache__", ".mypy_cache", ".ruff_cache"}


def unreadable(name: str, max_length: int) -> bool:
    """该绑定名是否须重取：长度不达阀值，或含非 ASCII（如希腊字母）."""
    return len(name) <= max_length or not name.isascii()


def sources(root: pathlib.Path):
    """待扫源文件: 跳过版本控制、虚拟环境与缓存目录."""
    for path in sorted(root.rglob("*.py")):
        if not SKIPPED_DIRS & set(path.parts):
            yield path


def parse(path: pathlib.Path) -> ast.Module:
    """读源为语法树; BOM 与非 UTF-8 字节按空树略过."""
    try:
        return ast.parse(path.read_text(encoding="utf-8-sig"))
    except (SyntaxError, UnicodeDecodeError):
        return ast.Module(body=[], type_ignores=[])


def report(root: pathlib.Path, max_length: int) -> list[str]:
    """每个源文件每个函数一行; 只列须重取的作用域.

    只收值绑定：循环与推导内的短名属惯例。阀值默认三，即二字符以下的名字入列。
    """
    lines = []
    for path in sources(root):
        tree = parse(path)
        for scope in ast.walk(tree):
            if not isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            values, loops = split_bindings(scope)
            # 循环与推导内的单字母属惯例，不计作候选。
            bad = sorted(
                name
                for name in values - DISCARDED - loops
                if unreadable(name, max_length)
            )
            if bad:
                lines.append(f"{path}:{scope.lineno} {scope.name}: {bad}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument(
        "--max-length",
        type=int,
        default=2,
        help="长度不超过此值的值绑定名入列（默认 2）",
    )
    args = parser.parse_args()

    lines = report(pathlib.Path(args.root), args.max_length)
    print("\n".join(lines) if lines else "无短名字绑定")


if __name__ == "__main__":
    main()

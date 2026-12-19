from conftest import SAMPLE_PY, git, make_repo  # noqa: F401
from repo_mri.analyzers import python_ast


def test_imports_resolved():
    a = python_ast.analyze_source(SAMPLE_PY)
    mods = [i.module for i in a.imports]
    assert "os" in mods
    assert "json" in mods
    assert "typing" in mods
    assert ".rel" in mods  # from .rel import thing -> module '.rel', level 1

    # `from . import sibling` -> the package itself is '.', symbols in names
    pkg_imports = [i for i in a.imports if i.module == "."]
    assert pkg_imports and pkg_imports[0].names == ["sibling"]
    assert pkg_imports[0].level == 1


def test_type_checking_flag():
    a = python_ast.analyze_source(
        "from __future__ import annotations\nfrom typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from x import Y\n"
    )
    # both the __future__ and typing imports are captured
    assert any(i.module == "typing" for i in a.imports)
    assert any(i.module == "__future__" for i in a.imports)


def test_exports_all_wins():
    src = "X = 1\ndef f():\n    pass\n__all__ = ['f']\n"
    a = python_ast.analyze_source(src)
    assert a.exports == ["f"]


def test_exports_without_all():
    a = python_ast.analyze_source(SAMPLE_PY)
    assert "public_fn" in a.exports
    assert "Public" in a.exports
    assert "MAX" in a.exports
    assert "_private" not in a.exports
    assert "__all__" in a.exports  # the trailing def


def test_branch_count_and_complexity():
    a = python_ast.analyze_source(SAMPLE_PY)
    # if(TYPE_CHECKING)=1, if+BoolOp=2, for=1, if=1, try+except=2 -> 7
    assert a.branch_count == 7
    assert a.complexity_score == a.branch_count + a.loc // 50


def test_parse_error_handled():
    a = python_ast.analyze_source("def broken(:\n")
    assert a.parse_ok is False
    assert a.error


def test_loc_counts_nonblank():
    a = python_ast.analyze_source("\n\nx = 1\n\n")
    assert a.loc == 1
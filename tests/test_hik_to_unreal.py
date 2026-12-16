# -*- coding: utf-8 -*-
"""HumanIK → Unreal Engine (hik_to_unreal/) の単体テスト (Maya も Unreal も要らない物だけ)。"""
import io
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_hik_shared_copies_match_dummy_effect_maker():
    sys.path.insert(0, os.path.join(REPO, "scripts"))
    import build_dist
    stale = [copy for _, copy in build_dist.stale_hik_shared()]
    assert not stale, "元と違う写しがあります。python scripts/build_dist.py --sync でそろえてください: %s" % stale


def test_hik_does_not_import_other_tools():
    for folder, _, files in os.walk(os.path.join(REPO, "hik_to_unreal")):
        for name in files:
            if name.endswith(".py"):
                text = io.open(os.path.join(folder, name), encoding="utf-8").read()
                for tool in ("dummy_effect_maker", "composition_guide"):
                    assert "import " + tool not in text and "from " + tool not in text, (name, tool)

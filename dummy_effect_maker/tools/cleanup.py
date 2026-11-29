# -*- coding: utf-8 -*-
"""このツール群で作成したノードを一括削除する。"""
from __future__ import absolute_import

from ..core import BaseTool, ToolError


class DeleteAllDummiesTool(BaseTool):
    label = u"ダミーエフェクトを全削除"
    menu = u"シーン"
    category = u"ユーティリティ"
    order = 900
    tooltip = u"Dummy Effect Maker で作成したノード (グループ・マテリアル等) を全て削除します。"

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu

        nodes = mu.list_tagged()
        if not nodes:
            ctx.log(u"  削除対象はありません")
            return 0
        answer = cmds.confirmDialog(
            title=self.label, message=u"%d 個のノードを削除します。よろしいですか？" % len(nodes),
            button=[u"削除", u"キャンセル"], defaultButton=u"キャンセル",
            cancelButton=u"キャンセル", dismissString=u"キャンセル")
        if answer != u"削除":
            ctx.log(u"  キャンセルしました")
            return 0

        # 画ぶれ・手ブレはカメラ側のチャンネルを元に戻してから消す
        from . import camera_shake
        for root in mu.all_effect_roots():
            if (cmds.getAttr(root + "." + mu.EFFECT_TYPE_ATTR) in camera_shake.SHAKE_TYPES
                    and not mu.is_baked(root)):
                camera_shake.release(cmds, mu, root)
        nodes = [n for n in nodes if cmds.objExists(n)]

        # 先に DAG を消すと子や接続ノードが連鎖で消えるので、残ったものだけ消す
        dag = [n for n in nodes if cmds.objectType(n, isAType="dagNode")]
        if dag:
            cmds.delete(dag)
        rest = [n for n in nodes if cmds.objExists(n)]
        if rest:
            cmds.delete(rest)
        ctx.log(u"  %d 個のノードを削除しました" % len(nodes))
        return len(nodes)


class DeleteSelectedEffectsTool(BaseTool):
    """アトリビュートエディタの「削除」から使う (タブ・メニューには出さない)。"""
    label = u"選択したエフェクトを削除"
    hidden = True
    tooltip = (u"選択しているエフェクトだけを削除します (ほかのエフェクトはそのまま)。\n"
               u"画ぶれ・手ブレはカメラを、着弾爆発は弾を元に戻してから消します。Ctrl+Z で戻せます。")

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu, preset
        roots = preset.selected_roots(cmds, mu)   # 画ぶれ・手ブレ・お化けブラーは、付けた物を選んでもよい
        if not roots:
            raise ToolError(u"削除するエフェクト (ルートか、その中の物) を選択してください")
        names = []
        for root in roots:
            if not cmds.objExists(root):
                continue
            names.append(root.split("|")[-1])
            delete_effect(cmds, mu, root)
            ctx.log(u"  %s を削除しました" % names[-1])
        return names


def dependents(cmds, mu, root):
    """root を使っているほかのエフェクトのルート (風を使う雨、弾を使う爆発など)。"""
    out = []
    for node in cmds.listConnections(root + ".message", source=False, destination=True) or []:
        node = cmds.ls(node, long=True)[0]
        if (node != root and cmds.attributeQuery(mu.EFFECT_TYPE_ATTR, node=node, exists=True)
                and node not in out):
            out.append(node)
    return out


def delete_effect(cmds, mu, root):
    """エフェクト 1 つを削除する (作った物・ルートの下の物ごと)。手を加えていた物は先に元に戻す。"""
    from . import camera_shake, explosion
    effect_type = cmds.getAttr(root + "." + mu.EFFECT_TYPE_ATTR)
    if effect_type == explosion.EFFECT_TYPE:
        explosion.release(cmds, mu, root)   # 当たって消えていた弾を戻して消す
        return
    if effect_type in camera_shake.SHAKE_TYPES:
        camera_shake.release(cmds, mu, root)   # カメラ (と注視点) を元に戻す (キーのあるチャンネルはそのまま)
    if cmds.attributeQuery(mu.OWNED_ATTR, node=root, exists=True):
        mu.delete_owned(root)
    if cmds.objExists(root):
        cmds.delete(root)

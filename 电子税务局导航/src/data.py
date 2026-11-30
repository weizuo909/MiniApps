# -*- coding: utf-8 -*-
"""全国电子税务局网址数据（整理自公开汇总资料，供本地导航使用）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

APP_NAME = "电子税务局导航"
APP_VERSION = "1.1.1"
APP_SUBTITLE = "官方网址聚合 · 快速跳转"


Category = Literal["national", "province", "city"]


@dataclass(frozen=True)
class LinkItem:
    """一条可跳转入口。"""

    name: str
    url: str
    category: Category
    index: int | None = None
    short: str = ""
    note: str = ""
    audience: str = ""
    keywords: tuple[str, ...] = ()

    def search_blob(self) -> str:
        """用于搜索的拼接文本（不含 note，避免山西/陕西交叉备注误命中）。"""
        parts = [
            self.name,
            self.short,
            self.audience,
            self.url.replace("https://", ""),
            *self.keywords,
        ]
        return " ".join(p for p in parts if p).lower()

    @property
    def host_hint(self) -> str:
        u = self.url.replace("https://", "").rstrip("/")
        return u

    @property
    def flag(self) -> str:
        host = self.url.split("//", 1)[-1].split("/", 1)[0]
        if ":" in host:
            return "端口"
        if self.category == "national":
            return "全国"
        if self.category == "city":
            return "单列"
        if "shaanxi" in self.url:
            return "双a"
        if self.short == "山西":
            return "单a"
        return ""


def _item(
    *,
    name: str,
    url: str,
    category: Category,
    index: int | None = None,
    short: str = "",
    note: str = "",
    audience: str = "",
    keywords: tuple[str, ...] = (),
) -> LinkItem:
    return LinkItem(
        name=name,
        url=url,
        category=category,
        index=index,
        short=short or name,
        note=note,
        audience=audience,
        keywords=keywords,
    )


# ---------------------------------------------------------------------------
# 一、全国统一入口
# ---------------------------------------------------------------------------

NATIONAL_LINKS: list[LinkItem] = [
    _item(
        name="自然人电子税务局（全国统一）",
        short="自然人",
        url="https://etax.chinatax.gov.cn",
        category="national",
        audience="个税汇算、专项附加扣除、纳税记录",
        keywords=("个税", "专项附加扣除", "纳税记录", "汇算清缴", "全国", "自然人"),
    ),
    _item(
        name="国家税务总局官网",
        short="总局官网",
        url="https://www.chinatax.gov.cn",
        category="national",
        audience="政策发布、门户导航、我要办税",
        keywords=("政策", "门户", "我要办税", "chinatax", "总局"),
    ),
]


# ---------------------------------------------------------------------------
# 二、各省（自治区、直辖市）
# ---------------------------------------------------------------------------

PROVINCE_LINKS: list[LinkItem] = [
    _item(index=1, name="北京市", url="https://etax.beijing.chinatax.gov.cn/", short="北京", category="province", keywords=("beijing", "京", "bj")),
    _item(index=2, name="天津市", url="https://etax.tianjin.chinatax.gov.cn/", short="天津", category="province", keywords=("tianjin", "津", "tj")),
    _item(index=3, name="河北省", url="https://etax.hebei.chinatax.gov.cn/", short="河北", category="province", keywords=("hebei", "冀", "hb")),
    _item(index=4, name="山西省", url="https://etax.shanxi.chinatax.gov.cn/", short="山西", category="province", note="域名 shanxi（单 a）", keywords=("shanxi", "晋", "sx")),
    _item(index=5, name="内蒙古自治区", url="https://etax.neimenggu.chinatax.gov.cn/", short="内蒙古", category="province", keywords=("neimenggu", "蒙", "内蒙", "nmg")),
    _item(index=6, name="辽宁省", url="https://etax.liaoning.chinatax.gov.cn/", short="辽宁", category="province", keywords=("liaoning", "辽", "ln")),
    _item(index=7, name="吉林省", url="https://etax.jilin.chinatax.gov.cn:8443/", short="吉林", category="province", note="端口 :8443", keywords=("jilin", "吉", "jl")),
    _item(index=8, name="黑龙江省", url="https://etax.heilongjiang.chinatax.gov.cn/", short="黑龙江", category="province", keywords=("heilongjiang", "黑", "hlj")),
    _item(index=9, name="上海市", url="https://etax.shanghai.chinatax.gov.cn/", short="上海", category="province", keywords=("shanghai", "沪", "sh")),
    _item(index=10, name="江苏省", url="https://etax.jiangsu.chinatax.gov.cn/", short="江苏", category="province", keywords=("jiangsu", "苏", "js")),
    _item(index=11, name="浙江省", url="https://etax.zhejiang.chinatax.gov.cn/", short="浙江", category="province", keywords=("zhejiang", "浙", "zj")),
    _item(index=12, name="安徽省", url="https://etax.anhui.chinatax.gov.cn/", short="安徽", category="province", keywords=("anhui", "皖", "ah")),
    _item(index=13, name="福建省", url="https://etax.fujian.chinatax.gov.cn/", short="福建", category="province", keywords=("fujian", "闽", "fj")),
    _item(index=14, name="江西省", url="https://etax.jiangxi.chinatax.gov.cn/", short="江西", category="province", keywords=("jiangxi", "赣", "jx")),
    _item(index=15, name="山东省", url="https://etax.shandong.chinatax.gov.cn/", short="山东", category="province", keywords=("shandong", "鲁", "sd")),
    _item(index=16, name="河南省", url="https://etax.henan.chinatax.gov.cn:8443/", short="河南", category="province", note="端口 :8443", keywords=("henan", "豫", "hn")),
    _item(index=17, name="湖北省", url="https://etax.hubei.chinatax.gov.cn/", short="湖北", category="province", keywords=("hubei", "鄂", "hub")),
    _item(index=18, name="湖南省", url="https://etax.hunan.chinatax.gov.cn/", short="湖南", category="province", keywords=("hunan", "湘", "hun")),
    _item(index=19, name="广东省", url="https://etax.guangdong.chinatax.gov.cn/", short="广东", category="province", keywords=("guangdong", "粤", "gd")),
    _item(index=20, name="广西壮族自治区", url="https://etax.guangxi.chinatax.gov.cn:8443/", short="广西", category="province", note="端口 :8443", keywords=("guangxi", "桂", "gx")),
    _item(index=21, name="海南省", url="https://etax.hainan.chinatax.gov.cn/", short="海南", category="province", keywords=("hainan", "琼", "hi")),
    _item(index=22, name="重庆市", url="https://etax.chongqing.chinatax.gov.cn/", short="重庆", category="province", keywords=("chongqing", "渝", "cq")),
    _item(index=23, name="四川省", url="https://etax.sichuan.chinatax.gov.cn/", short="四川", category="province", keywords=("sichuan", "川", "蜀", "sc")),
    _item(index=24, name="贵州省", url="https://etax.guizhou.chinatax.gov.cn/", short="贵州", category="province", keywords=("guizhou", "贵", "黔", "gz")),
    _item(index=25, name="云南省", url="https://etax.yunnan.chinatax.gov.cn/", short="云南", category="province", keywords=("yunnan", "云", "滇", "yn")),
    _item(index=26, name="西藏自治区", url="https://etax.xizang.chinatax.gov.cn:5100/", short="西藏", category="province", note="端口 :5100", keywords=("xizang", "藏", "xz")),
    _item(index=27, name="陕西省", url="https://etax.shaanxi.chinatax.gov.cn/", short="陕西", category="province", note="域名 shaanxi（双 a）", keywords=("shaanxi", "陕", "秦", "sn")),
    _item(index=28, name="甘肃省", url="https://etax.gansu.chinatax.gov.cn/", short="甘肃", category="province", keywords=("gansu", "甘", "陇", "gs")),
    _item(index=29, name="青海省", url="https://etax.qinghai.chinatax.gov.cn/", short="青海", category="province", keywords=("qinghai", "青", "qh")),
    _item(index=30, name="宁夏回族自治区", url="https://etax.ningxia.chinatax.gov.cn/", short="宁夏", category="province", keywords=("ningxia", "宁", "nx")),
    _item(index=31, name="新疆维吾尔自治区", url="https://etax.xinjiang.chinatax.gov.cn:8443/", short="新疆", category="province", note="端口 :8443", keywords=("xinjiang", "新", "xj")),
]


# ---------------------------------------------------------------------------
# 三、5 个计划单列市
# ---------------------------------------------------------------------------

CITY_LINKS: list[LinkItem] = [
    _item(index=32, name="大连市", url="https://etax.dalian.chinatax.gov.cn/", short="大连", category="city", note="计划单列市", keywords=("dalian", "连", "dl")),
    _item(index=33, name="宁波市", url="https://etax.ningbo.chinatax.gov.cn/", short="宁波", category="city", note="计划单列市", keywords=("ningbo", "甬", "nb")),
    _item(index=34, name="厦门市", url="https://etax.xiamen.chinatax.gov.cn/", short="厦门", category="city", note="计划单列市", keywords=("xiamen", "厦", "xm")),
    _item(index=35, name="青岛市", url="https://etax.qingdao.chinatax.gov.cn/", short="青岛", category="city", note="计划单列市", keywords=("qingdao", "青", "岛", "qd")),
    _item(index=36, name="深圳市", url="https://etax.shenzhen.chinatax.gov.cn/", short="深圳", category="city", note="计划单列市", keywords=("shenzhen", "深", "鹏", "sz")),
]


ALL_LINKS: list[LinkItem] = NATIONAL_LINKS + PROVINCE_LINKS + CITY_LINKS


CATEGORY_LABELS = {
    "all": "全部",
    "national": "全国",
    "province": "省级",
    "city": "单列市",
    "tips": "说明",
}


TIPS_TEXT = """【域名规律】etax.省份拼音.chinatax.gov.cn
山西 shanxi（单a）≠ 陕西 shaanxi（双a）
非标端口：吉林:8443  河南:8443  广西:8443  西藏:5100  新疆:8443

【新电子税务局】2024年12月全国统一规范上线；企业/自然人/代理机构可统一账号跨省办理。

【安全建议】优先走本工具或总局官网「我要办税」；登录前核验地址栏域名与锁形图标，勿点陌生短信/搜索广告链接。

【其他入口】发票查验、增值税发票综合服务、12366 等见各省门户「纳税服务」。正式办事以官方最新公告为准。
"""


# ---------------------------------------------------------------------------
# 模糊搜索
# ---------------------------------------------------------------------------

def _is_subsequence(q: str, text: str) -> bool:
    """q 的字符按序出现在 text 中（如 bj → beijing）。"""
    it = iter(text)
    return all(ch in it for ch in q)


def _confusable_ok(q: str, item: LinkItem) -> bool:
    """山西 shanxi / 陕西 shaanxi 互斥。"""
    if q == "shanxi":
        return item.short == "山西" or (
            "shanxi" in item.url and "shaanxi" not in item.url
        )
    if q == "shaanxi":
        return item.short == "陕西" or "shaanxi" in item.url
    return True


def fuzzy_score(query: str, item: LinkItem) -> float:
    """
    返回匹配分数，越高越靠前；<0 表示不匹配。
    支持：完整子串、多词 AND、拼音/简称、子序列、编辑相似度。
    """
    q = (query or "").strip().lower()
    if not q:
        return 0.0

    blob = item.search_blob()
    name = item.name.lower()
    short = item.short.lower()
    kws = [k.lower() for k in item.keywords]
    # 子序列/相似度只在名称与关键词上算，避免 etax.xxx 域名误匹配
    core_targets = [short, name, *kws]
    tokens = [t for t in re.split(r"[\s,，、]+", q) if t]

    if len(tokens) > 1:
        scores = [fuzzy_score(t, item) for t in tokens]
        if any(s < 0 for s in scores):
            return -1.0
        return sum(scores) / len(scores)

    q = tokens[0] if tokens else q
    if not _confusable_ok(q, item):
        # 仍允许通过其他中文名命中
        if q in ("shanxi", "shaanxi"):
            return -1.0

    # 1) 精确 / 前缀
    if q == short or q == name:
        return 200.0
    if short.startswith(q) or name.startswith(q):
        return 180.0
    if q in kws:
        return 170.0
    if any(k.startswith(q) for k in kws):
        return 150.0
    if q in short or q in name:
        return 140.0
    if q in blob:
        return 120.0 + max(0, 10 - blob.find(q))

    # 2) 子序列（拼音缩写 bj → beijing），仅 core
    if len(q) >= 2 and any(_is_subsequence(q, t) for t in core_targets if t):
        best_kw = max((SequenceMatcher(None, q, k).ratio() for k in kws), default=0.0)
        return 80.0 + best_kw * 30.0

    # 3) 编辑相似度（beijin → beijing）
    ratios = [SequenceMatcher(None, q, t).ratio() for t in core_targets if t]
    best = max(ratios) if ratios else 0.0
    thr = 0.75 if len(q) <= 2 else (0.62 if len(q) <= 4 else 0.55)
    if best >= thr:
        return best * 70.0

    return -1.0


def filter_links(query: str = "", category: str = "all") -> list[LinkItem]:
    """按分类 + 模糊搜索过滤，按相关度排序。"""
    if category == "national":
        items = list(NATIONAL_LINKS)
    elif category == "province":
        items = list(PROVINCE_LINKS)
    elif category == "city":
        items = list(CITY_LINKS)
    else:
        items = list(ALL_LINKS)

    q = (query or "").strip()
    if not q:
        return items

    scored: list[tuple[float, LinkItem]] = []
    for it in items:
        s = fuzzy_score(q, it)
        if s >= 0:
            scored.append((s, it))
    scored.sort(key=lambda x: (-x[0], x[1].index or 0))
    return [it for _, it in scored]

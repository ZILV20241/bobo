"""项目识别 / 意图识别 / 情绪强度 / 转人工决策。"""
from __future__ import annotations

import re

# 顺序即优先级：多意图平局时取先出现者
INTENT_RULES: dict[str, list[str]] = {
    "minor_refund": ["未成年", "小孩", "孩子", "误充", "小学生"],
    "ban_appeal": ["封号", "封禁", "误封", "解封", "冻结", "被盗", "被封"],
    "cheat_report": ["外挂", "开挂", "作弊", "脚本", "举报"],
    "ad_reward": ["广告", "激励视频", "视频奖励", "看广告", "看完没"],
    "stamina": ["体力", "精力"],
    "gacha": ["扭蛋", "抽卡", "抽奖", "保底", "概率", "十连", "单抽"],
    "save_lost": ["存档", "进度丢失", "进度没了", "进度不见", "数据丢失", "数据没了"],
    "wx_login": ["登录失败", "进不去", "授权失败", "微信登录", "登不上"],
    "account_recover": ["账号找回", "找回账号", "换绑", "手机号换了", "登录不了",
                        "上不去", "找不回", "账号找", "换手机", "换微信", "迁移", "同步"],
    "price_protection": ["价保", "降价", "差价", "贵了", "补差"],
    "address_change": ["改地址", "改收货", "地址错", "换地址", "地址填错"],
    "invoice": ["发票", "开票", "税号", "报销"],
    "size": ["尺码", "偏大", "偏小", "身高", "体重", "穿多大", "码数"],
    "exchange": ["换货", "换一件", "换个码", "换尺码", "换颜色"],
    "return": ["退货", "寄回", "退回", "退回去", "运费险", "色差"],
    "refund": ["退款", "退钱", "退我", "不想要了", "退了吧", "仅退款", "到账", "多久退",
               "能退吗", "退不退"],
    "item_lost": ["道具", "装备", "丢失", "不见了", "没了", "数据异常", "强化", "碎片", "重复英雄"],
    "recharge": ["充值", "648", "首充", "礼包", "扣款", "没到账", "未到账", "不到账",
                 "补单", "代充", "钻石没到"],
    "event_reward": ["活动", "奖励", "没发", "领取", "兑换码", "礼包码", "分享"],
    "game_bug": ["bug", "卡顿", "闪退", "进不去", "掉线", "补偿", "黑屏", "维护", "停机"],
    "logistics": ["物流", "快递", "到哪", "发货", "配送", "签收", "运单", "几天到",
                  "没收到", "揽收", "缺货", "没货", "断货"],
    "coupon": ["优惠券", "满减", "活动价", "折扣", "券"],
    "complaint": ["投诉", "差评", "太差", "垃圾", "骗子", "曝光", "12315", "工商",
                  "起诉", "质量", "有问题", "破损"],
    "greeting": ["你好", "在吗", "在么", "有人吗"],
    "thanks": ["谢谢", "感谢", "好的", "收到", "麻烦了"],
    # 兜底类放在最后，避免抢占更具体的意图
    "other": ["客服", "联系方式", "怎么联系", "电话", "工作时间", "几点上班"],
}

NEGATIVE_WORDS = ["垃圾", "骗子", "气死", "恶心", "太差", "什么破", "投诉", "等很久", "没人管",
                  "敷衍", "糊弄", "差评", "曝光", "12315", "退钱", "骗人", "垃圾游戏", "垃圾店"]
POSITIVE_WORDS = ["谢谢", "感谢", "好的", "麻烦", "辛苦", "满意", "棒"]

PROJECT_HINTS = {
    "ecom_shop_a": ["A品牌", "旗舰店A", "连衣裙", "女装"],
    "game_b": ["B游戏", "少侠", "服务器", "区服", "角色"],
    "ecom_shop_c": ["C数码", "充电器", "数据线", "耳机", "手机壳"],
    "egg_duck": ["超能下蛋鸭", "下蛋鸭", "鸭鸭", "扭蛋", "英雄", "弹射"],
    "speed_rush": ["一路狂飙", "狂飙", "车手", "词条", "车队", "飙车"],
}


def detect_intent(text: str) -> tuple[str, float]:
    """返回 (意图, 置信度)。按命中关键词数量与意图优先级打分。"""
    best, best_score = "other", 0.0
    for intent, kws in INTENT_RULES.items():
        hits = sum(1 for kw in kws if kw in text)
        if not hits:
            continue
        # 长关键词命中权重更高
        len_bonus = max((len(kw) for kw in kws if kw in text), default=0) * 0.05
        score = hits + len_bonus
        if score > best_score:
            best, best_score = intent, score
    conf = min(0.98, 0.45 + 0.13 * best_score) if best != "other" else 0.35
    return best, round(conf, 3)


def emotion_score(text: str) -> float:
    neg = sum(1 for w in NEGATIVE_WORDS if w in text)
    pos = sum(1 for w in POSITIVE_WORDS if w in text)
    raw = neg * 0.3 - pos * 0.1
    # 感叹号、连续问号加重
    if text.count("!") + text.count("！") >= 2:
        raw += 0.1
    if "??" in text or "？？" in text:
        raw += 0.08
    return round(max(0.0, min(1.0, raw)), 3)


def detect_project(text: str, channel: str | None, projects: dict[str, dict]) -> tuple[str, float]:
    """无显式项目时按渠道 + 关键词判项目。"""
    best, best_score = None, 0.0
    for pid, cfg in projects.items():
        score = 0.0
        if channel and channel in cfg.get("channels", []):
            score += 1.0
        for kw in PROJECT_HINTS.get(pid, []):
            if kw in text:
                score += 1.5
        if score > best_score:
            best, best_score = pid, score
    if best is None:
        # 兜底：取第一个在线项目
        best = next(iter(projects))
        best_score = 0.0
    total = max(1.0, best_score + 1.5)
    return best, round(min(0.99, best_score / total + 0.2), 3)


def should_escalate(cfg: dict, *, emotion: float, conf: float, intent: str,
                    is_vip: bool, turn: int) -> tuple[bool, str]:
    esc = cfg.get("escalation", {})
    for kw in esc.get("keywords", []):
        if kw in intent:
            return True, f"敏感关键词:{kw}"
    if emotion >= esc.get("emotion_threshold", 0.75):
        return True, f"情绪过载:{emotion}"
    if is_vip and esc.get("vip_always_human"):
        return True, "VIP客户"
    if intent in ("complaint", "minor_refund"):
        return True, f"高风险意图:{intent}"
    if conf < 0.42:
        return True, f"低置信度:{conf}"
    if turn >= esc.get("max_auto_turns", 3):
        return True, "多轮未闭环"
    return False, ""

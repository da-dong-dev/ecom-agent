"""主图的节点。

命名约定：**节点名跟出口名，函数名加 `_exit` 后缀**。
节点名出现在 trace / 边 / 路由表 / SSE 帧里，是**跨章不变的契约**；
函数体则在后续章节被整体替换（知识变子图、规则变 8 状态流水线）。
"""
from app.config import get_settings
from app.core import coref
from app.core.confirm import ACTION_TICKET, sign_action
from app.core.llm import LLMFormatError, structured_call
from app.core.prompts import (
    INTENT_PARAMETERS,
    INTENT_TOOL_NAME,
    intent_messages,
)
from app.core.tracer import record_span
from app.db.models import utcnow
from app.graph.params import extract_order_id
from app.graph.routing import (
    DEFAULT_INTENT,
    FALLBACK_ROUTE,
    INTENT_TO_ROUTE,
    ROUTE_NAMES,
)
from app.graph.state import ConversationState


async def resolve_reference(state: ConversationState) -> dict:
    """指代消解：把「那单 / 这个 / 它」补成完整问句（M3）。

    - **resume 轮直接透传**：用户回「1001」是在补槽位，不需要改写；
    - 其余交给 `coref.resolve`；失败时它自己回落原句，不会阻断本轮；
    - `resolved_query` 是下游唯一读的字段，`raw_query` 永远保留原文。
    """
    raw = state.get("raw_query", "")
    if state.get("resume_route"):
        return {"resolved_query": raw, "resumed": True}

    history = state.get("history") or []
    summary = state.get("summary")
    started = utcnow()
    resolved, mode = await coref.resolve(raw, history, summary=summary)
    trace_id = state.get("trace_id")
    if trace_id:
        await record_span(
            trace_id=trace_id,
            name="coref",
            start_at=started,
            end_at=utcnow(),
            attrs={
                "mode": mode,
                "history_count": len(history),
                "summary_used": bool(summary),
                "before": raw[:200],
                "after": resolved[:200],
            },
        )
    return {"resolved_query": resolved, "resumed": False}


async def classify(query: str) -> tuple[str, float, bool]:
    """一次 LLM 调用判意图，返回 `(intent, confidence, multi_intent)`。

    `multi_intent` 表示"这句话里还有别的诉求"。它与 confidence **不是一回事**：

    | 情况 | confidence | multi_intent |
    |---|---|---|
    | 句子模糊、系统拿不准 | 低 | false |
    | 两个诉求都很明确、主诉求也确定 | **可以很高** | **true** |

    混在一个数里，下游就没法区分"该追问澄清"还是"该让用户二选一"。

    **本章只产出这个信号，不消费**：Ch02 是单轮，没有 `pending_question` 可挂；
    Ch05 才会据此生成「您想先处理哪一件？」并记住等的是哪个选择。

    **可恢复的错误一律降级成「其他」**（模型没按格式返回、意图越界）——
    分类失败最多是这轮走兜底，不该让请求挂掉。
    **不可恢复的错误直接上抛**（鉴权失败、超时、限流）——那是配置或服务问题，
    吞掉会变成"所有问题都答不上来"的假象，反而更难排查。
    """
    try:
        data = await structured_call(
            INTENT_TOOL_NAME, INTENT_PARAMETERS, intent_messages(query)
        )
    except LLMFormatError:
        return DEFAULT_INTENT, 0.0, False

    intent = str(data.get("intent", ""))
    if intent not in INTENT_TO_ROUTE:          # 越界：模型返回了清单外的词
        return DEFAULT_INTENT, 0.0, False
    confidence = float(data.get("confidence", 0.0))
    return intent, confidence, bool(data.get("multi_intent", False))


async def classify_intent(state: ConversationState) -> dict:
    """意图分类节点：读 `resolved_query`（空则回落原话），写 intent / 置信度 / route。

    `route` 必须在这里写进 state——条件边函数没有写权限。它与 `route_by_intent`
    查同一张 `INTENT_TO_ROUTE`，所以 state 里的 route 和图实际走的分支不会不一致。

    `multi_intent` 写入 state；为 true 时先把 route 设为 fallback，
    交给 E 出口做一次澄清，不按主诉求继续往下跑。
    """
    # 槽位命中后由 API 写 resume_route：不调模型，直接回原出口
    resume = state.get("resume_route")
    if resume in ROUTE_NAMES:
        return {
            "intent": state.get("intent"),
            "intent_confidence": 1.0,
            "multi_intent": False,
            "route": resume,
            "resumed": True,
        }

    query = state.get("resolved_query") or state.get("raw_query", "")
    intent, confidence, multi_intent = await classify(query)
    if multi_intent:
        # 先别急着按主诉求往下跑：用户一句话里还有别的诉求，
        # 直接问“哪一单”会让用户以为被忽略了。先澄清顺序。
        return {
            "intent": intent,
            "intent_confidence": confidence,
            "multi_intent": True,
            "route": FALLBACK_ROUTE,
        }
    return {
        "intent": intent,
        "intent_confidence": confidence,
        "multi_intent": False,
        "route": INTENT_TO_ROUTE.get(intent, FALLBACK_ROUTE),
    }


# ── 各出口 ────────────────────────────────────────────────
# 每个出口一个函数（或子图），便于独立替换与独立测试。
# Ch04 之后五个出口全部是真实实现，占位机制已删除。


async def human_exit(state: ConversationState) -> dict:
    """D 转人工：话术 + `transfer_human`，投诉场景再给一个「创建工单」确认动作。

    写操作由用户点击确认后才执行（Ch10）：
    - 动作里只带签名令牌和预览，**不建工单**；
    - 直接「转人工」短路（state 为空）不生成建单动作；
    - 关掉 `ENABLE_WRITE_ACTIONS` 可回退到只转人工。
    """
    query = (state.get("raw_query") or state.get("resolved_query") or "").strip()
    actions: list[dict] = [{"type": "transfer_human"}]

    user_id = state.get("user_id")
    conversation_id = state.get("conversation_id")
    if get_settings().enable_write_actions and user_id and conversation_id:
        order_id = state.get("order_id") or extract_order_id(query)
        ticket_type = "投诉"
        description = (query or "用户请求转人工")[:200]
        token = sign_action(
            {
                "act": ACTION_TICKET,
                "uid": user_id,
                "cid": conversation_id,
                "ticket_type": ticket_type,
                "order_id": order_id,
                "description": description,
            }
        )
        actions.insert(
            0,
            {
                "type": "confirm_ticket",
                "token": token,
                "preview": {
                    "ticket_type": ticket_type,
                    "order_id": order_id,
                    "description": description,
                },
            },
        )

    answer = "已为您转接人工客服，请稍候。人工客服会尽快与您联系。"
    if any(action.get("type") == "confirm_ticket" for action in actions):
        answer += "\n\n如需留档给客服，可点下方「创建工单」。"

    return {
        "answer": answer,
        "actions": actions,
        "is_placeholder": False,
    }


# ── E 出口：三脚本（零模型）──────────────────────────────────
# 用关键词命中即可，不调模型：闲聊/致谢这类输入不值得一次 LLM 调用，
# 而且模型可能"过度发挥"，把一句"谢谢"答成一段推销。
#
# 局限（本章接受）：纯关键词，遇到"谢谢你，那退货怎么弄"这种**寒暄 + 业务**
# 的混合句，会靠 `_has_business_intent` 排除脚本、走兜底——比误判成"致谢"好。

_SOCIAL_WORDS = ("在吗", "在不在", "你好", "您好", "hi", "hello", "有人吗")
# 身份/能力类问题：不是“没听懂”，而是用户想确认“你是谁、能做什么”。
# 不能只靠 _SOCIAL_WORDS，否则「你是谁」会掉进 UNKNOWN_REPLY + 转人工。
_SELF_INTRO_WORDS = (
    "你是谁", "你叫什么", "你是什么", "你是机器人", "你是ai",
    "你能做什么", "你能干什么", "你会什么", "介绍一下你",
)
_THANKS_WORDS = ("谢谢", "多谢", "谢啦", "感谢", "好的", "好滴", "嗯", "收到", "辛苦了")
# 出现这些词说明用户在问业务，不能按寒暄/致谢处理
_BUSINESS_WORDS = (
    "退", "换", "订单", "物流", "快递", "发票", "优惠券", "券",
    "会员", "积分", "库存", "多少钱", "价保", "地址",
)

SOCIAL_REPLY = "在的，请问有什么可以帮您？"
THANKS_REPLY = "不客气，还有其他可以帮您的吗？"
MULTI_INTENT_REPLY = (
    "您这句话里提到了不止一件事，想先处理哪一件？"
    "可以告诉我是退款、查订单/物流，还是政策问题。"
)
SELF_INTRO_REPLY = (
    "我是电商售后智能客服，可以帮您查订单、算退款，也能解释退货、"
    "物流和优惠券规则。您可以直接描述问题，复杂情况可以点「转人工」。"
)
UNKNOWN_REPLY = "抱歉，这个问题我暂时没能理解。您可以换个说法，或者点「转人工」由客服跟进。"


def _has_business_intent(text: str) -> bool:
    return any(word in text for word in _BUSINESS_WORDS)


def _matches(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)


async def fallback_exit(state: ConversationState) -> dict:
    """E 兜底：闲聊 / 致谢 / 无法处理，三分支。

    顺序有讲究：**先排除业务意图**，再判断寒暄与致谢。
    否则「谢谢你，那退货怎么弄」会被答成「不客气」。
    """
    query = (state.get("resolved_query") or state.get("raw_query") or "").strip()

    if state.get("multi_intent"):
        return {"answer": MULTI_INTENT_REPLY, "is_placeholder": False}

    if query and not _has_business_intent(query):
        if _matches(query.lower(), _SELF_INTRO_WORDS):
            return {"answer": SELF_INTRO_REPLY, "is_placeholder": False}
        if _matches(query, _SOCIAL_WORDS):
            return {"answer": SOCIAL_REPLY, "is_placeholder": False}
        if _matches(query, _THANKS_WORDS):
            return {"answer": THANKS_REPLY, "is_placeholder": False}

    return {
        "answer": UNKNOWN_REPLY,
        "actions": [{"type": "transfer_human"}],
        "is_placeholder": False,
    }

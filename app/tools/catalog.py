"""模型可调用的只读工具目录。

**导入即注册**：`react.py` 导入本模块后，`registry.REGISTRY` 里就有了四个工具。
规则出口要用同一批工具时，也导入这里，不再各写一份定义。

四个工具都是只读的；`create_ticket` / `submit_refund` 这类写操作不在这里注册，
模型也就看不到。
"""
from app.core.format import yuan_text
from app.core.retrieval import search as search_kb
from app.tools import orders as order_tools
from app.tools.orders import ToolResult
from app.tools.registry import build_spec, register


def _with_amount_text(data: dict) -> dict:
    """订单金额从「分」换成「元」，别让模型直接念 124900。"""
    out = dict(data)
    amount = out.pop("amount", None)
    if amount is not None:
        out["amount_text"] = yuan_text(int(amount))
    return out


def _with_price_text(data: dict) -> dict:
    """库存价格同样换成「元」；rows 逐行处理。"""
    out = dict(data)
    if isinstance(out.get("rows"), list):
        rows = []
        for row in out["rows"]:
            item = dict(row)
            price = item.pop("price", None)
            if price is not None:
                item["price_text"] = yuan_text(int(price))
            rows.append(item)
        out["rows"] = rows
        return out
    price = out.pop("price", None)
    if price is not None:
        out["price_text"] = yuan_text(int(price))
    return out


async def _query_order(args: dict, user_id: str) -> ToolResult | dict:
    result = await order_tools.query_order(args["order_id"], user_id=user_id)
    if result.ok and result.data:
        return ToolResult(True, None, _with_amount_text(result.data))
    return result


async def _query_logistics(args: dict, user_id: str) -> ToolResult | dict:
    order = await order_tools.query_order(args["order_id"], user_id=user_id)
    if not order.ok:
        return order
    tracking_no = (order.data or {}).get("tracking_no")
    if not tracking_no:
        return ToolResult(False, "not_found", {"message": "该订单暂无物流信息"})
    return await order_tools.query_logistics(tracking_no, user_id=user_id)


async def _query_stock(args: dict, user_id: str) -> ToolResult | dict:
    result = await order_tools.query_stock(args["sku_id"], args.get("spec"))
    if result.ok and result.data:
        return ToolResult(True, None, _with_price_text(result.data))
    return result


async def _search_kb(args: dict, user_id: str) -> ToolResult | dict:
    hits = await search_kb(args["query"], top_k=args["top_k"])
    return ToolResult(True, None, {"hits": hits})


register(
    build_spec(
        "query_order",
        "按订单号查询订单状态、金额、下单时间、物流单号。用户问某笔订单时使用。",
        {
            "order_id": {
                "type": "string",
                "description": "4 位以上订单号，例如 1001",
            }
        },
        ("order_id",),
        _query_order,
        str_fields=("order_id",),
    )
)

register(
    build_spec(
        "query_logistics",
        "按订单号查询物流轨迹。内部会先取物流单号再查轨迹，直接传订单号即可。",
        {
            "order_id": {
                "type": "string",
                "description": "4 位以上订单号，例如 1001",
            }
        },
        ("order_id",),
        _query_logistics,
        str_fields=("order_id",),
    )
)

register(
    build_spec(
        "query_stock",
        "按型号查询库存、价格与货态。可再传规格缩小范围。",
        {
            "sku_id": {"type": "string", "description": "商品型号，例如 ST-20"},
            "spec": {"type": "string", "description": "规格，例如 星光灰；不确定可不传"},
        },
        ("sku_id",),
        _query_stock,
        upper_fields=("sku_id",),
        str_fields=("spec",),
    )
)

register(
    build_spec(
        "search_kb",
        "检索售后政策与规则知识库。只有检索到证据时才依据它回答，并标注引用编号。",
        {
            "query": {"type": "string", "description": "检索关键词或问题"},
            "top_k": {
                "type": "integer",
                "description": "返回条数，1-5，默认 3",
                "minimum": 1,
                "maximum": 5,
            },
        },
        ("query",),
        _search_kb,
        str_fields=("query",),
        int_fields={"top_k": (3, 1, 5)},
    )
)

"""Personal fact access scope shared by the consent API and outbound gateway."""

from __future__ import annotations

from backend.fact_types import supported_categories

FACT_ACCESS_SCOPE_VERSION = "fact-access-v2"
FACT_ACCESS_FACT_CATEGORIES = tuple(supported_categories())
FACT_ACCESS_PURPOSES = (
    "requirement_extraction",
    "candidate_planning",
    "material_drafting",
)
FACT_ACCESS_OPERATION_TYPES = ("agent_run", "material_draft")
FACT_ACCESS_GRANT_TTL_SECONDS = 15 * 60

FACT_ACCESS_CONSENT_SCOPE = (
    "授权归属当前用户并覆盖本人全部事项与全部模型处理用途：要求抽取、候选规划、材料草拟。"
    "打开后不再逐次确认；关闭后停止依赖常驻授权的事实出站，并撤销未使用的临时同意。"
)

FACT_ACCESS_DATA_HANDLING = (
    "要求抽取仅发送事实键目录；候选规划发送事实键目录、事项相关事实值与后端自查结果；"
    "材料草拟发送所选事实值。公开来源、事项目标与公开范围始终发送，无需授权。"
    "模型服务按其自身数据处理条款处理请求。"
)

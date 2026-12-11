"""业务错误码（docs/design/技术设计.md §10），导入本模块即完成注册。"""

from __future__ import annotations

from adp_core.errors import register_error_codes

UNSUPPORTED_FILE = 30001
FILE_UNREADABLE = 30002
REVIEW_TIMEOUT = 30003
TOO_MANY_PAGES = 30004
FILE_TOO_LARGE = 30005
TASK_NOT_FINISHED = 30006
CHECKLIST_INVALID = 30007
NO_ACTIVE_CHECKLIST = 30008

register_error_codes(
    {
        UNSUPPORTED_FILE: (400, "文件格式不支持，仅支持 docx / pdf"),
        FILE_UNREADABLE: (422, "文件损坏、加密或无法解析"),
        REVIEW_TIMEOUT: (504, "审查超时"),
        TOO_MANY_PAGES: (413, "页数超过上限"),
        FILE_TOO_LARGE: (413, "文件超过大小上限"),
        TASK_NOT_FINISHED: (409, "任务未完成，结果不可下载"),
        CHECKLIST_INVALID: (422, "清单 YAML 校验失败"),
        NO_ACTIVE_CHECKLIST: (409, "当前合同类型没有激活的清单"),
    }
)

from __future__ import annotations

from enum import Enum


class SidebarSection(str, Enum):
    PROFILES = "Hồ sơ và tài nguyên"
    PROVIDER = "Nhà cung cấp"
    INPUTS_OUTPUTS = "Đầu vào và đầu ra"
    GENERATION = "Tạo nội dung"
    RENDER = "Kết xuất"
    ADVANCED = "Nâng cao"
    RUNTIME = "Môi trường chạy"

    def __str__(self) -> str:
        return self.value


SIDEBAR_SECTION_ORDER = (
    SidebarSection.INPUTS_OUTPUTS,
    SidebarSection.PROFILES,
    SidebarSection.PROVIDER,
    SidebarSection.GENERATION,
    SidebarSection.RENDER,
    SidebarSection.ADVANCED,
    SidebarSection.RUNTIME,
)
